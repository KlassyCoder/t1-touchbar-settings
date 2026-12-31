project('t1-touchbar-settings', version: '0.1.0',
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

install_data(
  'data/icons/hicolor/scalable/actions/adw-entry-edit-symbolic.svg',
  install_dir: get_option('datadir') / 'icons' / 'hicolor' / 'scalable' / 'actions',
)

python.install_sources(
  files(
    't1touchbar/__init__.py',
    't1touchbar/__main__.py',
    't1touchbar/application.py',
    't1touchbar/window.py',
    't1touchbar/detection.py',
    't1touchbar/fprintd.py',
    't1touchbar/prefs.py',
  ),
  subdir: 't1touchbar',
  pure: false,
)

python.install_sources(
  files(
    't1touchbar/pages/__init__.py',
    't1touchbar/pages/common.py',
    't1touchbar/pages/fingerprints.py',
    't1touchbar/pages/touchbar.py',
  ),
  subdir: 't1touchbar/pages',
  pure: false,
)