Name:           highnet
Version:        1.0.0
Release:        1%{?dist}
Summary:        HighNet Linux VM management GUI and TUI
License:        Proprietary
BuildArch:      x86_64
Requires:       python3 >= 3.10
Requires:       python3-flask >= 3.0
Requires:       python3-cryptography >= 41
Requires:       qemu-system-x86-core
Requires:       qemu-img
Requires:       xdg-utils
# GPU sharing is optional; the CUDA/Vulkan runtime helpers need host drivers that
# are not bundled. Do not turn optional GPU-driver requirements into hard RPM
# install-time dependencies.
%global __requires_exclude_from ^/opt/highnet/(llama-runtime|lupine-runtime)/
Source0:        highnet-linux-%{version}.tar.gz

# The bundled Bun executable is self-contained; RPM's default strip pass breaks it.
%global __os_install_post %{nil}
# All native runtimes are prebuilt upstream binaries, so Fedora's automatic
# debuginfo/debugsource subpackages are empty and make rpmbuild fail.
%global debug_package %{nil}

%description
HighNet GUI and TUI plus the Linux QEMU VM control backend.

%prep
%setup -q -n highnet-linux-%{version}

%build

%install
mkdir -p %{buildroot}
cp -a opt usr etc %{buildroot}/

%files
/opt/highnet
/usr/bin/highnet-gui
/usr/bin/highnet-vm
/usr/bin/highnet-tui
/usr/share/applications/highnet.desktop
/usr/share/doc/highnet/README.linux.md
/usr/share/doc/highnet/THIRD_PARTY_NOTICES.md
/etc/highnet/highnet.env.example

%changelog
* Wed Jan 01 2025 HighNet <support@highnet.invalid> - 1.0.0-1
- Initial Linux package
