project('t1-touchbar-settings', 'c', version: '0.2.2',
  license: 'MIT',
  meson_version: '>= 1.3')

python = import('python').find_installation('python3')

install_data(
  'data/com.klass.t1touchbar.gschema.xml',
  install_dir: get_option('datadir') / 'glib-2.0/schemas',
)
install_data(
  'data/com.klass.t1touchbar.desktop',
  install_dir: get_option('datadir') / 'applications',
)
install_data(
  'data/com.klass.t1touchbar.policy',
  install_dir: get_option('datadir') / 'polkit-1' / 'actions',
)

# Used by Adw.EntryRow but missing from Ubuntu's Yaru icon theme.
install_data(
  'data/icons/hicolor/scalable/actions/adw-entry-edit-symbolic.svg',
  install_dir: get_option('datadir') / 'icons' / 'hicolor' / 'scalable' / 'actions',
)
install_data(
  'data/icons/hicolor/scalable/apps/com.klass.t1touchbar.svg',
  install_dir: get_option('datadir') / 'icons' / 'hicolor' / 'scalable' / 'apps',
)

install_data(
  'data/t1-repair',
  install_dir: get_option('libdir') / 't1-touchbar-settings',
  install_mode: 'rwxr-xr-x',
)
# Same script at a second path, which polkit always protects with a password.
install_data(
  'data/t1-repair',
  rename: 't1-repair-admin',
  install_dir: get_option('libdir') / 't1-touchbar-settings',
  install_mode: 'rwxr-xr-x',
)

install_data(
  'data/49-t1-touchbar-settings.rules',
  install_dir: get_option('sysconfdir') / 'polkit-1' / 'rules.d',
)

# Applies the saved Touch Bar brightness at startup.
unit_dir = get_option('prefix') / 'lib' / 'systemd' / 'system'
install_data('data/t1-touchbar-brightness.service', install_dir: unit_dir)
install_symlink(
  't1-touchbar-brightness.service',
  pointing_to: '../t1-touchbar-brightness.service',
  install_dir: unit_dir / 'multi-user.target.wants',
)

# fp3gen: builds FP3 mirror blobs (needs glib-2.0 dev at build time).
# If the build fails, t1-repair sync-mirror dies with a clear message and
# leaves the existing mirror in place.
glib_dep = dependency('glib-2.0')
executable(
  'fp3gen',
  ['data/fp3gen.c'],
  dependencies: glib_dep,
  install_dir: get_option('libdir') / 't1-touchbar-settings',
  install: true,
)

# Reads and sets the battery charge limit in the SMC.
executable(
  'smc-charge-limit',
  ['data/smc-charge-limit.c'],
  install_dir: get_option('libdir') / 't1-touchbar-settings',
  install: true,
)
install_data(
  'packaging/copyright',
  install_dir: get_option('datadir') / 'doc' / 't1-touchbar-settings',
)

python.install_sources(
  files(
    't1touchbar/__init__.py',
    't1touchbar/__main__.py',
    't1touchbar/application.py',
    't1touchbar/window.py',
    't1touchbar/detection.py',
    't1touchbar/fprintd.py',
    't1touchbar/names.py',
    't1touchbar/prefs.py',
    't1touchbar/repair.py',
  ),
  subdir: 't1touchbar',
  pure: false,
)

python.install_sources(
  files(
    't1touchbar/pages/__init__.py',
    't1touchbar/pages/battery.py',
    't1touchbar/pages/common.py',
    't1touchbar/pages/fingerprints.py',
    't1touchbar/pages/touchbar.py',
  ),
  subdir: 't1touchbar/pages',
  pure: false,
)