// The desktop entry deliberately uses the managed interpreter, independent of PATH.
package main

import (
	_ "embed"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
)

//go:embed desktop_host.py
var entry string

func launch() error {
	self, err := os.Executable()
	if err != nil {
		return err
	}
	home := filepath.Dir(filepath.Dir(self))
	python := filepath.Join(home, "runtime", "bin", "python")
	if runtime.GOOS == "windows" {
		python = filepath.Join(home, "runtime", "Scripts", "python.exe")
	}
	args := []string{"-I", "-B", "-X", "utf8", "-c", entry}
	stop := len(os.Args) == 2 && os.Args[1] == "--stop"
	if stop {
		args = append(args, "--stop")
	}
	cmd := exec.Command(python, args...)
	cmd.Dir = home
	cmd.Env = append(os.Environ(), "OEA_HOME="+home)
	hide(cmd)
	if err := cmd.Run(); err != nil {
		if stop {
			if cmd.ProcessState != nil && cmd.ProcessState.ExitCode() == 4 {
				return fmt.Errorf("Finish running work and uploads before exiting OEA.")
			}
			return fmt.Errorf("No matching desktop Host. For a foreground Host use Ctrl+C in its original terminal.")
		}
		return fmt.Errorf("Could not open OEA (%v). Check the installed version, data format and local port.", err)
	}
	return nil
}

func main() {
	if err := launch(); err != nil {
		showFailure(err.Error())
		os.Exit(1)
	}
}
