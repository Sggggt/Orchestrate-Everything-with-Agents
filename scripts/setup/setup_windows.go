package main

import (
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

const pythonPath = "python.exe"
const workbench = "OEA-Workbench.exe"
const vcURL = "https://aka.ms/vc14/vc_redist.x64.exe"

// build.py selects the newer of the CPython and native MSVC redistributables.
var vcMinimum = "14.44.35211.0"
var user = syscall.NewLazyDLL("user32.dll")
var kernel = syscall.NewLazyDLL("kernel32.dll")

func wide(text string) *uint16 {
	value, _ := syscall.UTF16PtrFromString(text)
	return value
}

func hasDesktop() bool {
	station, _, _ := user.NewProc("GetProcessWindowStation").Call()
	var flags [3]uint32
	ok, _, _ := user.NewProc("GetUserObjectInformationW").Call(station, 1, uintptr(unsafe.Pointer(&flags)), unsafe.Sizeof(flags), 0)
	return ok != 0 && flags[2]&1 != 0 // WSF_VISIBLE
}

func hide(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x08000000} // CREATE_NO_WINDOW
}

func waitForExit(pid int) error {
	handle, err := syscall.OpenProcess(syscall.SYNCHRONIZE, false, uint32(pid))
	if errors.Is(err, syscall.Errno(87)) { // ERROR_INVALID_PARAMETER: already exited
		return nil
	}
	if err != nil {
		return err
	}
	defer syscall.CloseHandle(handle)
	status, err := syscall.WaitForSingleObject(handle, 90000)
	if status == syscall.WAIT_TIMEOUT {
		return errors.New("OEA is still running. Exit OEA and retry Setup")
	}
	return err
}

func alert(message string, flags uintptr) uintptr {
	choice, _, _ := user.NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(wide(message))),
		uintptr(unsafe.Pointer(wide("OEA Setup"))), flags)
	return choice
}

func showFailure(message string) { alert(message, 0x10) }

func localized(zh, en string) string {
	language, _, _ := kernel.NewProc("GetUserDefaultUILanguage").Call()
	if language&0x3ff == 4 {
		return zh
	}
	return en
}

// The private UI runtime is not available until extraction finishes.
func progress(gui bool, message string, work func() error) error {
	if !gui {
		return work()
	}
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	size := user.NewProc("GetSystemMetrics")
	w, _, _ := size.Call(0)
	h, _, _ := size.Call(1)
	window, _, _ := user.NewProc("CreateWindowExW").Call(0x81, uintptr(unsafe.Pointer(wide("STATIC"))),
		uintptr(unsafe.Pointer(wide(message))), 0x90000201, (w-460)/2, (h-80)/2, 460, 80, 0, 0, 0, 0)
	if window == 0 {
		return work()
	}
	defer user.NewProc("DestroyWindow").Call(window)
	user.NewProc("UpdateWindow").Call(window)
	done := make(chan error, 1)
	go func() { done <- work() }()
	tick := time.NewTicker(60 * time.Millisecond)
	defer tick.Stop()
	peek, dispatch := user.NewProc("PeekMessageW"), user.NewProc("DispatchMessageW")
	var msg [6]uintptr // MSG on Windows x64
	for {
		select {
		case err := <-done:
			return err
		case <-tick.C:
			for {
				ok, _, _ := peek.Call(uintptr(unsafe.Pointer(&msg)), window, 0, 0, 1)
				if ok == 0 {
					break
				}
				dispatch.Call(uintptr(unsafe.Pointer(&msg)))
			}
		}
	}
}

func currentVC() bool {
	var key syscall.Handle
	if err := syscall.RegOpenKeyEx(syscall.HKEY_LOCAL_MACHINE,
		wide(`SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64`), 0,
		syscall.KEY_QUERY_VALUE|syscall.KEY_WOW64_64KEY, &key); err != nil {
		return false
	}
	defer syscall.RegCloseKey(key)
	var actual [5]uint32
	for i, name := range []string{"Installed", "Major", "Minor", "Bld", "Rbld"} {
		kind, size := uint32(0), uint32(4)
		if err := syscall.RegQueryValueEx(key, wide(name), nil, &kind,
			(*byte)(unsafe.Pointer(&actual[i])), &size); err != nil || kind != syscall.REG_DWORD || size != 4 {
			return false
		}
	}
	var minimum [4]uint32
	if n, _ := fmt.Sscanf(vcMinimum, "%d.%d.%d.%d", &minimum[0], &minimum[1], &minimum[2], &minimum[3]); n != 4 || actual[0] != 1 {
		return false
	}
	for i, required := range minimum {
		if actual[i+1] < required {
			return false
		}
		if actual[i+1] > required {
			break
		}
	}
	for _, dll := range []string{"vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll"} {
		handle, _, _ := kernel.NewProc("LoadLibraryExW").Call(uintptr(unsafe.Pointer(wide(dll))), 0, 0x800) // System32 only
		if handle == 0 {
			return false
		}
		syscall.FreeLibrary(syscall.Handle(handle))
	}
	return true
}

func downloadVC(path string) error {
	client := http.Client{Timeout: 3 * time.Minute, CheckRedirect: func(req *http.Request, via []*http.Request) error {
		host := strings.ToLower(req.URL.Hostname())
		if len(via) > 5 || req.URL.Scheme != "https" ||
			(host != "aka.ms" && host != "download.visualstudio.microsoft.com" && host != "download.microsoft.com") {
			return errors.New("unexpected Microsoft runtime download address")
		}
		return nil
	}}
	response, err := client.Get(vcURL)
	if err != nil {
		return err
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return errors.New(response.Status)
	}
	file, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return err
	}
	const limit = 128 << 20
	size, err := io.Copy(file, io.LimitReader(response.Body, limit+1))
	if size > limit {
		err = errors.New("unexpected Microsoft installer size")
	}
	return errors.Join(err, file.Close())
}

// Use Windows Authenticode and the system PowerShell modules. No path is interpolated into a command.
func systemCommand(path, script string) error {
	var directory [260]uint16
	n, _, err := kernel.NewProc("GetSystemDirectoryW").Call(uintptr(unsafe.Pointer(&directory[0])), uintptr(len(directory)))
	if n == 0 || n >= uintptr(len(directory)) {
		return err
	}
	base := filepath.Join(syscall.UTF16ToString(directory[:]), "WindowsPowerShell", "v1.0")
	cmd := exec.Command(filepath.Join(base, "powershell.exe"), "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
		"-Command", "$ErrorActionPreference='Stop'; "+script)
	cmd.Dir = base
	cmd.Env = append(os.Environ(), "PSModulePath="+filepath.Join(base, "Modules"), "OEA_REDIST_PATH="+path)
	hide(cmd)
	return cmd.Run()
}

func validateVC(path string) error {
	return systemCommand(path, `
$signature = Get-AuthenticodeSignature -LiteralPath $env:OEA_REDIST_PATH
if ($signature.Status -ne 'Valid' -or
    $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne 'Microsoft Corporation' -or
    (Get-Item -LiteralPath $env:OEA_REDIST_PATH).VersionInfo.OriginalFilename -ne 'vc_redist.x64.exe') { exit 1 }
`)
}

func installVC() (err error) {
	dir, err := os.MkdirTemp("", "oea-vc-")
	if err != nil {
		return err
	}
	defer func() { err = errors.Join(err, os.RemoveAll(dir)) }()
	path := filepath.Join(dir, "VC_redist.x64.exe")
	if err := downloadVC(path); err != nil {
		return fmt.Errorf("Download failed: %w", err)
	}
	// Keep the exact download read-locked through verification and installer launch.
	handle, err := syscall.CreateFile(wide(path), syscall.GENERIC_READ, syscall.FILE_SHARE_READ, nil, syscall.OPEN_EXISTING, 0, 0)
	if err != nil {
		return err
	}
	defer syscall.CloseHandle(handle)
	if err := validateVC(path); err != nil {
		return fmt.Errorf("Cannot verify Microsoft's x64 installer signature (%w). Nothing was run", err)
	}
	return systemCommand(path, `
$process = Start-Process -FilePath $env:OEA_REDIST_PATH -ArgumentList '/install','/norestart' -WindowStyle Normal -Wait -PassThru
exit $process.ExitCode
`)
}

func prerequisites(gui bool) error {
	if currentVC() {
		return nil
	}
	need := localized("需要 Microsoft Visual C++ v14 x64 "+vcMinimum+" 或更高版本。",
		"Microsoft Visual C++ v14 x64 "+vcMinimum+" or later is required.") + "\n" + vcURL
	if !gui {
		return errors.New(need)
	}
	reason := ""
	choices := localized("是 — 从微软下载并验证签名，然后打开安装程序。Windows 可能会请求管理员授权。\n否 — 在浏览器中打开微软官方下载链接，手动安装。\n取消 — 退出 OEA 安装。",
		"Yes — Download from Microsoft, verify the signature and open the installer. Windows may ask for permission.\nNo — Open the official download in your browser.\nCancel — Exit OEA Setup.")
	for {
		switch alert(reason+need+"\n\n"+choices, 0x233) {
		case 6:
			if err := progress(true, localized("OEA · 正在准备微软运行库…", "OEA · Preparing Microsoft Visual C++…"), installVC); err != nil {
				var exit *exec.ExitError
				if errors.As(err, &exit) && exit.ExitCode() == 3010 {
					return errors.New(localized("请重启 Windows 以完成运行库安装，然后重新运行 OEA 安装程序。",
						"Restart Windows to finish installing Visual C++, then run OEA Setup again"))
				}
				reason = localized("运行库安装未完成。可以重试或选择手动安装。", "Runtime installation incomplete. Retry or install manually.") + "\n" + err.Error() + "\n\n"
			} else {
				reason = localized("运行库仍不可用，请尝试修复或重启 Windows。", "The runtime is still unavailable. Try Repair or restart Windows.") + "\n\n"
			}
		case 7:
			shell := syscall.NewLazyDLL("shell32.dll")
			shell.NewProc("ShellExecuteW").Call(0, 0, uintptr(unsafe.Pointer(wide(vcURL))), 0, 0, 1)
			if alert(localized("安装 x64 运行库后，请点击重试。", "After installing the x64 runtime, choose Retry.")+"\n"+vcURL, 0x45) != 4 {
				return reported
			}
			reason = localized("运行库仍不可用。", "The runtime is still unavailable.") + "\n\n"
		default:
			return reported
		}
		if currentVC() {
			return nil
		}
	}
}
