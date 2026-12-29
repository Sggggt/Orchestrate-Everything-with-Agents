package main

import (
	"os/exec"
	"syscall"
	"unsafe"
)

func hide(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x08000000} // CREATE_NO_WINDOW
}

func showFailure(message string) {
	title, _ := syscall.UTF16PtrFromString("OEA")
	detail, _ := syscall.UTF16PtrFromString(message)
	syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(detail)), uintptr(unsafe.Pointer(title)), 0x10)
}
