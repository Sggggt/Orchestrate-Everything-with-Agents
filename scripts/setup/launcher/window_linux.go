package main

import (
	"fmt"
	"os"
	"os/exec"
)

func hide(cmd *exec.Cmd) {}

func showFailure(message string) {
	fmt.Fprintln(os.Stderr, message)
	if _, err := exec.LookPath("notify-send"); err == nil {
		exec.Command("notify-send", "OEA", message).Run()
	}
}
