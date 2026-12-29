package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestUnattendedMissingRuntime(t *testing.T) {
	previous := vcMinimum
	t.Cleanup(func() { vcMinimum = previous })
	vcMinimum = "999.0.0.0"
	if err := prerequisites(false); err == nil || !strings.Contains(err.Error(), vcURL) {
		t.Fatalf("expected manual download guidance for an unavailable prerequisite, got %v", err)
	}
}

func TestRejectUnsignedRuntime(t *testing.T) {
	path := filepath.Join(t.TempDir(), "VC_redist.x64.exe")
	if err := os.WriteFile(path, []byte("unsigned"), 0600); err != nil {
		t.Fatal(err)
	}
	if validateVC(path) == nil {
		t.Fatal("an unsigned download must not be launched")
	}
}
