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
	"strconv"
	"strings"
)

//go:embed python.tar.gz
var python []byte

//go:embed setup.pyz
var bundle []byte

var digest, version string
var upgradeState = flag.Bool("upgrade-state", false, "back up and upgrade stopped older state")
var allowIncompatible = flag.Bool("allow-incompatible-sessions", false, "continue a silent upgrade when remote conversations may no longer resume")
var desktop = flag.String("desktop-dir", "", "override the desktop shortcut directory")
var waitFor = flag.Int("wait-for", 0, "wait for the previous OEA desktop process to exit")

func installationHome() (string, error) {
	if home := os.Getenv("OEA_HOME"); home != "" {
		if !filepath.IsAbs(home) {
			return "", errors.New("OEA_HOME must be an absolute path")
		}
		return filepath.Clean(home), nil
	}
	user, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}
	base := filepath.Join(user, ".oea")
	data, err := os.ReadFile(filepath.Join(base, "install-location"))
	if os.IsNotExist(err) {
		return base, nil
	}
	if err != nil {
		return "", err
	}
	home := strings.TrimRight(string(data), "\r\n")
	if !filepath.IsAbs(home) {
		return "", errors.New("the saved OEA location is invalid. Check install-location or specify OEA_HOME")
	}
	if !installed(home) {
		// Older uninstallers kept the pointer even before the first launch.
		// Only a completed install may replace it, after checking again.
		if vacated(home) {
			return base, nil
		}
		return "", fmt.Errorf("the saved OEA installation is unavailable at %s. Reconnect the drive or specify the original OEA_HOME", home)
	}
	return filepath.Clean(home), nil
}

func vacated(home string) bool {
	parent := filepath.Dir(home)
	if info, err := os.Stat(parent); err != nil || !info.IsDir() || parent == home {
		return false
	}
	info, err := os.Lstat(home)
	if err != nil {
		return os.IsNotExist(err)
	}
	if !info.IsDir() {
		return false
	}
	for _, name := range []string{"data", "runtime", "bin", "setup.lock"} {
		if _, err := os.Lstat(filepath.Join(home, name)); !os.IsNotExist(err) {
			return false
		}
	}
	return true
}

func installed(home string) bool {
	for _, item := range []string{"data/oea.sqlite", "bin/" + workbench} {
		if info, err := os.Stat(filepath.Join(home, item)); err == nil && info.Mode().IsRegular() {
			return true
		}
	}
	return false
}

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

func prepare(dir string) error {
	h := sha256.New()
	h.Write(python)
	h.Write(bundle)
	if fmt.Sprintf("%x", h.Sum(nil)) != digest {
		return errors.New("damaged Setup payload, download Setup again")
	}
	if err := unpack(dir); err != nil {
		return err
	}
	return os.WriteFile(filepath.Join(dir, "setup.pyz"), bundle, 0600)
}

func run(gui bool) (err error) {
	home, err := installationHome()
	if err != nil {
		return err
	}
	if *waitFor != 0 {
		if err := waitForExit(*waitFor); err != nil {
			return err
		}
	}
	if err := prerequisites(gui); err != nil {
		return err
	}
	dir, err := os.MkdirTemp("", "oea-setup-")
	if err != nil {
		return err
	}
	defer func() { err = errors.Join(err, os.RemoveAll(dir)) }()
	fmt.Println("Preparing OEA Setup", version)
	if err := progress(gui, "OEA Setup · Preparing the installer…", func() error { return prepare(dir) }); err != nil {
		return err
	}
	args := []string{"-I", "-B", "-X", "utf8"}
	mode := "decline"
	if gui {
		args = append(args, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import wizard; sys.exit(wizard.main(*sys.argv[1:]))")
		mode = "wizard"
	}
	if *upgradeState {
		mode = "approve"
	}
	args = append(args, filepath.Join(dir, "setup.pyz"), home, version, *desktop, mode)
	if gui {
		auto := *waitFor > 0 && os.Getenv("OEA_HOME") != "" && installed(home)
		args = append(args, strconv.FormatBool(auto))
	} else if *allowIncompatible {
		args = append(args, "--allow-incompatible-sessions")
	}
	cmd := exec.Command(filepath.Join(dir, "python", pythonPath), args...)
	cmd.Dir = dir
	hide(cmd)
	if gui {
		var diagnostic bytes.Buffer
		cmd.Stderr = &diagnostic
		if err := cmd.Run(); err != nil {
			if cmd.ProcessState != nil && cmd.ProcessState.ExitCode() == 3 {
				return reported
			}
			return fmt.Errorf("Could not open the installation wizard (%w). %s", err, diagnostic.String())
		}
		return nil
	}
	cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
	if err := cmd.Run(); err != nil {
		return err
	}
	fmt.Println("Installed:", filepath.Join(home, "bin", workbench))
	return nil
}

var reported = errors.New("installation stopped in the wizard")

func main() {
	noStart := flag.Bool("no-start", false, "install without starting the Host or opening a browser")
	info := flag.Bool("version", false, "print the bundled OEA version")
	flag.Parse()
	if *info {
		fmt.Println(version)
		return
	}
	if flag.NArg() != 0 || (*desktop != "" && !filepath.IsAbs(*desktop)) ||
		*waitFor < 0 || *waitFor > 0x7fffffff || *waitFor == os.Getpid() {
		flag.Usage()
		os.Exit(2)
	}
	gui := !*noStart && hasDesktop()
	if err := run(gui); err != nil {
		fmt.Fprintln(os.Stderr, "OEA Setup:", err)
		if gui && !errors.Is(err, reported) {
			showFailure(err.Error())
		}
		os.Exit(1)
	}
}
