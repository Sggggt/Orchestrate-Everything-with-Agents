// The desktop entry deliberately uses the managed interpreter, independent of PATH.
package main

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
)

//go:embed desktop_host.py
var entry string

//go:embed desktop_update.py
var updater string

//go:embed desktop_tray.py
var tray string

// The private modules travel in a pipe so neither command-line length limits
// nor a writable directory on the Python import path are needed.
const bootstrap = `import json, sys, types
for name, source in zip(("desktop_update", "desktop_tray", "desktop_host"), json.load(sys.stdin)):
    module = types.ModuleType(name)
    sys.modules[name] = module
    exec(compile(source, name + ".py", "exec"), module.__dict__)
module.main(int(sys.argv.pop(1)))
`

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
	source, err := json.Marshal([]string{updater, tray, entry})
	if err != nil {
		return err
	}
	args := []string{"-I", "-B", "-X", "utf8", "-c", bootstrap, strconv.Itoa(os.Getpid())}
	stop := len(os.Args) == 2 && os.Args[1] == "--stop"
	if stop {
		args = append(args, "--stop")
	}
	cmd := exec.Command(python, args...)
	cmd.Stdin = bytes.NewReader(source)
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
