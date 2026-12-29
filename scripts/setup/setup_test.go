package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestInstallationHome(t *testing.T) {
	user := t.TempDir()
	t.Setenv("HOME", user)
	t.Setenv("USERPROFILE", user)
	t.Setenv("OEA_HOME", "")
	defaultHome := filepath.Join(user, ".oea")
	if home, err := installationHome(); err != nil || home != defaultHome {
		t.Fatalf("first installation: %s, %v", home, err)
	}
	if err := os.Mkdir(defaultHome, 0700); err != nil {
		t.Fatal(err)
	}
	custom := filepath.Join(user, "自定义 OEA")
	if err := os.WriteFile(filepath.Join(defaultHome, "install-location"), []byte(custom), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := installationHome(); err == nil {
		t.Fatal("an unavailable custom location must not switch to a new home")
	}
	if err := os.MkdirAll(filepath.Join(custom, "data"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(custom, "data", "oea.sqlite"), nil, 0600); err != nil {
		t.Fatal(err)
	}
	if home, err := installationHome(); err != nil || home != custom {
		t.Fatalf("retained data: %s, %v", home, err)
	}
	t.Setenv("OEA_HOME", defaultHome)
	if home, err := installationHome(); err != nil || home != defaultHome {
		t.Fatalf("explicit home: %s, %v", home, err)
	}
	t.Setenv("OEA_HOME", "relative")
	if _, err := installationHome(); err == nil {
		t.Fatal("relative paths must be rejected")
	}
}
