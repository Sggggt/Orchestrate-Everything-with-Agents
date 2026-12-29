// The setup binary is built in an external directory with two verified inputs.
package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	_ "embed"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
)

//go:embed python.tar.gz
var python []byte

//go:embed setup.pyz
var bundle []byte

var digest, version string
var upgradeState = flag.Bool("upgrade-state", false, "back up and upgrade stopped older state")
var desktop = flag.String("desktop-dir", "", "override the desktop shortcut directory")

func unpack(dir string) error {
	root, err := os.OpenRoot(dir)
	if err != nil {
		return err
	}
	defer root.Close()
	gz, err := gzip.NewReader(bytes.NewReader(python))
	if err != nil {
		return err
	}
	defer gz.Close()
	archive := tar.NewReader(gz)
	for {
		h, err := archive.Next()
		if err == io.EOF {
			return nil
		}
		if err != nil {
			return err
		}
		name := filepath.FromSlash(h.Name)
		if err = root.MkdirAll(filepath.Dir(name), 0755); err != nil {
			return err
		}
		switch h.Typeflag {
		case tar.TypeDir:
			err = root.MkdirAll(name, 0755)
		case tar.TypeReg:
			var f *os.File
			f, err = root.OpenFile(name, os.O_CREATE|os.O_EXCL|os.O_WRONLY, h.FileInfo().Mode().Perm()|0600)
			if err == nil {
				_, err = io.Copy(f, archive)
				if closeErr := f.Close(); err == nil {
					err = closeErr
				}
			}
		case tar.TypeSymlink:
			if filepath.IsAbs(h.Linkname) || !filepath.IsLocal(filepath.Join(filepath.Dir(name), h.Linkname)) {
				return fmt.Errorf("unsafe link in runtime: %s", name)
			}
			err = root.Symlink(h.Linkname, name)
		case tar.TypeLink:
			err = root.Link(h.Linkname, name)
		default:
			return fmt.Errorf("unexpected runtime entry: %s", name)
		}
		if err != nil {
			return err
		}
	}
}

func install(home string, noStart bool) (err error) {
	h := sha256.New()
	h.Write(python)
	h.Write(bundle)
	if fmt.Sprintf("%x", h.Sum(nil)) != digest {
		return errors.New("damaged Setup payload, download Setup again")
	}
	dir, err := os.MkdirTemp("", "oea-setup-")
	if err != nil {
		return err
	}
	defer func() { err = errors.Join(err, os.RemoveAll(dir)) }()
	fmt.Println("Preparing the private Python runtime...")
	if err = unpack(dir); err != nil {
		return err
	}
	installer := filepath.Join(dir, "setup.pyz")
	if err = os.WriteFile(installer, bundle, 0600); err != nil {
		return err
	}
	py := filepath.Join(dir, "python", "bin", "python3")
	if runtime.GOOS == "windows" {
		py = filepath.Join(dir, "python", "python.exe")
	}
	mode := "ask"
	if noStart {
		mode = "decline"
	}
	if *upgradeState {
		mode = "approve"
	}
	cmd := exec.Command(py, "-I", "-B", "-X", "utf8", installer, home, version, *desktop, mode)
	cmd.Stdin = os.Stdin
	cmd.Dir = dir
	cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
	return cmd.Run()
}

func run(noStart bool) error {
	home := os.Getenv("OEA_HOME")
	if home == "" {
		user, err := os.UserHomeDir()
		if err != nil {
			return err
		}
		home = filepath.Join(user, ".oea")
	}
	if !filepath.IsAbs(home) {
		return errors.New("OEA_HOME must be an absolute path")
	}
	fmt.Println("OEA Setup", version)
	if err := install(home, noStart); err != nil {
		return err
	}
	exe := "OEA-Workbench"
	if runtime.GOOS == "windows" {
		exe += ".exe"
	}
	path := filepath.Join(home, "bin", exe)
	fmt.Println("Installed:", path)
	if noStart {
		return nil
	}
	if runtime.GOOS == "linux" && os.Getenv("DISPLAY") == "" && os.Getenv("WAYLAND_DISPLAY") == "" {
		fmt.Println("No graphical session. Start the Host with", filepath.Join(home, "bin", "oea"), "serve")
		return nil
	}
	cmd := exec.Command(path)
	cmd.Dir = home
	if err := cmd.Start(); err != nil {
		return err
	}
	return cmd.Process.Release()
}

func main() {
	noStart := flag.Bool("no-start", false, "install without starting the Host or opening a browser")
	info := flag.Bool("version", false, "print the bundled OEA version")
	flag.Parse()
	if *info {
		fmt.Println(version)
		return
	}
	if flag.NArg() != 0 || (*desktop != "" && !filepath.IsAbs(*desktop)) {
		flag.Usage()
		os.Exit(2)
	}
	if err := run(*noStart); err != nil {
		fmt.Fprintln(os.Stderr, "OEA Setup:", err)
		if runtime.GOOS == "windows" && !*noStart {
			fmt.Println("Press Enter to close.")
			var line string
			fmt.Scanln(&line)
		}
		os.Exit(1)
	}
}
