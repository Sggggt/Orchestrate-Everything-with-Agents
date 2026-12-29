// OEA's maintenance entry runs independently of the runtime it is removing.
package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
)

func run() error {
	self, err := os.Executable()
	if err != nil {
		return err
	}
	home := filepath.Dir(filepath.Dir(self))
	args := os.Args[1:]
	if runtime.GOOS == "windows" {
		// Windows holds executable images open. Relaunch a temporary copy and let
		// the original process release its image before retiring the program.
		if len(args) >= 2 && args[0] == "--maintenance-home" {
			home, args = args[1], args[2:]
		} else {
			temp, err := os.MkdirTemp("", "oea-remove-")
			if err != nil {
				return err
			}
			helper := filepath.Join(temp, "OEA-Uninstall.exe")
			data, err := os.ReadFile(self)
			if err != nil {
				return err
			}
			if err := os.WriteFile(helper, data, 0700); err != nil {
				return err
			}
			cmd := exec.Command(helper, append([]string{"--maintenance-home", home}, args...)...)
			cmd.Dir = temp
			cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
			if err := cmd.Start(); err != nil {
				return err
			}
			return cmd.Process.Release()
		}
	}
	if !filepath.IsAbs(home) {
		return fmt.Errorf("expected an absolute installation directory")
	}
	tmp, err := os.MkdirTemp("", "oea-maintenance-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(tmp)
	base := filepath.Join(home, "runtime", "base", "python")
	python := filepath.Join(base, "bin", "python3")
	if runtime.GOOS == "windows" {
		python = filepath.Join(base, "pythonw.exe")
	}
	// Use a short-lived, independent interpreter so an open DLL cannot strand
	// a partially removed environment. Never fall back to an interpreter on PATH.
	copy := exec.Command(python, "-I", "-B", "-c",
		"import shutil,sys;shutil.copytree(sys.argv[1],sys.argv[2],symlinks=True);shutil.copyfile(sys.argv[3],sys.argv[4])",
		base, filepath.Join(tmp, "python"), filepath.Join(home, "runtime", "uninstall.pyz"), filepath.Join(tmp, "remove.pyz"))
	copy.Dir = tmp
	if err := copy.Run(); err != nil {
		return err
	}
	py := filepath.Join(tmp, "python", "bin", "python3")
	if runtime.GOOS == "windows" {
		py = filepath.Join(tmp, "python", "pythonw.exe")
	}
	cmd := exec.Command(py, append([]string{"-I", "-B", "-X", "utf8", filepath.Join(tmp, "remove.pyz"), home}, args...)...)
	cmd.Dir = tmp
	cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
	if err := cmd.Run(); err != nil {
		return err
	}
	return nil
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, "OEA uninstall:", err)
		os.Exit(1)
	}
}
