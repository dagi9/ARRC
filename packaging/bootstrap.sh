#!/bin/bash
# ARRC Portable Bootstrap Script
# Auto-installs mandatory system dependencies for ARRC

set -euo pipefail

echo "ARRC Portable Bootstrap"
echo "========================"
echo ""

# Detect distribution
if [[ -f /etc/os-release ]]; then
    . /etc/os-release
    DISTRO_ID="$ID"
    DISTRO_VERSION="$VERSION_ID"
else
    echo "ERROR: Cannot detect Linux distribution"
    exit 1
fi

echo "Detected: $PRETTY_NAME"
echo ""

# Check if running as root (for package installation)
if [[ $EUID -eq 0 ]]; then
    SUDO=""
else
    SUDO="sudo"
    echo "This script needs to install system packages via apt."
    echo "You will be prompted for your sudo password."
    echo ""
    read -p "Continue? [y/N] " -n 1 -r
    echo ""
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        echo "Aborted."
        exit 1
    fi
fi

# Check for Debian-based
if [[ "$DISTRO_ID" != "debian" && "$DISTRO_ID" != "ubuntu" && "$DISTRO_ID" != "linuxmint" && "$DISTRO_ID" != "pop" && "$DISTRO_ID" != "elementary" ]]; then
    echo "WARNING: This bootstrap script is designed for Debian-based distributions."
    echo "Your distribution ($DISTRO_ID) may not be fully supported."
    echo ""
    read -p "Continue anyway? [y/N] " -n 1 -r
    echo ""
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        echo "Aborted."
        exit 1
    fi
fi

# Update package list
echo "Updating package list..."
$SUDO apt-get update

# Install mandatory system dependencies
echo "Installing mandatory system dependencies..."
$SUDO apt-get install -y \
    python3 \
    python3-venv \
    python3-yaml \
    python3-pip \
    redis-server

echo ""
echo "System dependencies installed successfully!"
echo ""

# Create ARRC directories
echo "Creating ARRC directories..."
mkdir -p ~/.config/arrc
mkdir -p ~/.local/share/arrc/venvs
mkdir -p ~/.local/share/arrc/logs
mkdir -p ~/.cache/arrc
chmod 700 ~/.config/arrc ~/.local/share/arrc ~/.local/share/arrc/venvs

echo ""
echo "Bootstrap complete!"
echo ""
echo "Next steps:"
echo "  1. Run ARRC: ./arrc-desktop"
echo "  2. Complete the setup wizard (configures NVIDIA API key, LiteLLM, etc.)"
echo "  3. For model inference, ensure you have a NVIDIA NIM API key"
echo ""
