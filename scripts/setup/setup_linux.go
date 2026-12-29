package main

import (
	"errors"
	"os"
	"os/exec"
	"syscall"
	"time"
)

const pythonPath = "bin/python3"
const workbench = "OEA-Workbench"

func hasDesktop() bool         { return os.Getenv("DISPLAY") != "" || os.Getenv("WAYLAND_DISPLAY") != "" }
func hide(cmd *exec.Cmd)       {}
func prerequisites(bool) error { return nil }

func waitForExit(pid int) error {
	end := time.Now().Add(90 * time.Second)
	for time.Now().Before(end) {
		if err := syscall.Kill(pid, 0); err != nil {
			if errors.Is(err, syscall.ESRCH) {
				return nil
			}
			return err
		}
		time.Sleep(200 * time.Millisecond)
	}
	return errors.New("OEA is still running. Exit OEA and retry Setup")
}

func progress(gui bool, message string, work func() error) error {
	if gui {
		if path, err := exec.LookPath("zenity"); err == nil {
			cmd := exec.Command(path, "--progress", "--pulsate", "--no-cancel", "--auto-close", "--title=OEA", "--text", message)
			if input, err := cmd.StdinPipe(); err == nil {
				if cmd.Start() == nil {
					defer cmd.Wait()
				}
				defer input.Close()
			}
		}
	}
	return work()
}

func showFailure(message string) {
	if path, err := exec.LookPath("zenity"); err == nil {
		exec.Command(path, "--error", "--no-markup", "--title=OEA Setup", "--text", message).Run()
	} else if path, err := exec.LookPath("notify-send"); err == nil {
		exec.Command(path, "OEA Setup", message).Run()
	}
}
