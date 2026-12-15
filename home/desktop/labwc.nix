{ pkgs, commands }:
let
  touchpad = pkgs.writeShellApplication {
    name = "labwc-touchpad";
    runtimeInputs = [ pkgs.gnused pkgs.gnugrep pkgs.labwc pkgs.libnotify ];
    text = ''
      rc="$XDG_RUNTIME_DIR/dotfiles-labwc.xml"
      mode=yes
      if grep -q '<sendEventsMode>yes</sendEventsMode>' "$rc"; then mode=no; fi
      sed -i "s|<sendEventsMode>.*</sendEventsMode>|<sendEventsMode>$mode</sendEventsMode>|" "$rc"
      labwc --reconfigure
      notify-send -t 1500 "Touchpad: $mode"
    '';
  };
  help = pkgs.writeShellApplication {
    name = "labwc-keys";
    runtimeInputs = [ pkgs.rofi ];
    text = ''
      rofi -dmenu -i -no-custom -no-history -p 'Shortcuts (W = Win)' \
        < "''${XDG_CONFIG_HOME:-$HOME/.config}/labwc/keys.txt" >/dev/null
    '';
  };
  paths = pkgs.writeText "labwc-commands.json" (builtins.toJSON (commands // {
    help = "${help}/bin/labwc-keys";
    touchpad = "${touchpad}/bin/labwc-touchpad";
  }));
  generated = pkgs.runCommand "labwc-config" { } ''
    mkdir "$out"
    cd "$out"
    ${pkgs.python3}/bin/python3 ${./labwc.py} ${paths}
  '';
in {
  "labwc/rc.xml".source = "${generated}/rc.xml";
  "labwc/keys.txt".source = "${generated}/keys.txt";
}
