{ config, lib, pkgs, mnpSrc, ... }:
let
  inherit (lib) mkEnableOption mkIf mkOption types;
  mnpo = config.lweb.mnpo;
  wg = config.lweb.wireguard;
  python = pkgs.python3.withPackages (ps: [ ps.cryptography ]);
in
{
  options.lweb.mnpo = {
    enable = mkEnableOption "the authenticated MNP overlay UDP daemon (wire v3 only)";
    configFile = mkOption {
      type = types.str;
      default = "/etc/lweb/mnpo.json";
      description = "Peer allowlist and bind configuration for lweb_mnpo.py.";
    };
    testOnBoot = mkOption {
      type = types.bool;
      default = true;
      description = "Run the loopback-only MNPO conformance test when the node identity key exists.";
    };
    openFirewall = mkOption {
      type = types.bool;
      default = false;
      description = "Open the configured MNPO UDP port in the host firewall.";
    };
    udpPort = mkOption {
      type = types.port;
      default = 4413;
      description = "MNPO UDP port; must match the port in mnpo.json.";
    };
  };

  options.lweb.wireguard = {
    enable = mkEnableOption "the optional kernel WireGuard direct NAT-punch link";
    configFile = mkOption {
      type = types.str;
      default = "/etc/lweb/wg.json";
      description = "Dedicated-uplink WireGuard and rendezvous configuration.";
    };
  };

  config = lib.mkMerge [
    (mkIf mnpo.enable {
      networking.firewall.allowedUDPPorts = lib.optionals mnpo.openFirewall [ mnpo.udpPort ];

      systemd.services.lweb-mnpo = {
        description = "L-Web MNP overlay daemon (authenticated wire v3)";
        wantedBy = [ "multi-user.target" ];
        after = [ "network-online.target" ];
        wants = [ "network-online.target" ];
        unitConfig.ConditionPathExists = mnpo.configFile;
        environment = {
          LWEB_STATE = "/var/lib/lweb";
          LWEB_RUN = "/run/lweb";
          LWEB_MNPO_CONFIG = mnpo.configFile;
        };
        serviceConfig = {
          Type = "simple";
          ExecStart = "${python}/bin/python3 ${mnpSrc}/lweb_mnpo.py";
          User = "lweb";
          Group = "lweb";
          StateDirectory = "lweb";
          RuntimeDirectory = "lweb";
          RuntimeDirectoryPreserve = true;
          Restart = "on-failure";
          RestartSec = 3;
          NoNewPrivileges = true;
          PrivateTmp = true;
          PrivateDevices = true;
          ProtectHome = true;
          ProtectSystem = "strict";
          ProtectKernelTunables = true;
          ProtectKernelModules = true;
          ProtectControlGroups = true;
          LockPersonality = true;
          MemoryDenyWriteExecute = true;
          RestrictAddressFamilies = [ "AF_UNIX" "AF_INET" ];
          ReadWritePaths = [ "/var/lib/lweb" "/run/lweb" ];
        };
      };

      systemd.services.lweb-mnpotest = mkIf mnpo.testOnBoot {
        description = "L-Web MNPO wire-v3 loopback conformance test";
        wantedBy = [ "multi-user.target" ];
        unitConfig.ConditionPathExists = "/var/lib/lweb/node_ed25519.key";
        environment = {
          LWEB_STATE = "/var/lib/lweb";
          LWEB_RUN = "/run/lweb";
        };
        serviceConfig = {
          Type = "oneshot";
          ExecStart = "${python}/bin/python3 ${mnpSrc}/lweb_mnpotest.py";
          User = "lweb";
          Group = "lweb";
          StateDirectory = "lweb";
          RuntimeDirectory = "lweb";
          PrivateNetwork = true;
          NoNewPrivileges = true;
          PrivateTmp = true;
          ProtectHome = true;
          ProtectSystem = "strict";
          RestrictAddressFamilies = [ "AF_UNIX" "AF_INET" ];
          ReadWritePaths = [ "/var/lib/lweb" "/run/lweb" ];
          TimeoutStartSec = 120;
        };
      };
    })

    (mkIf wg.enable {
      boot.kernelModules = [ "wireguard" ];
      environment.systemPackages = [ pkgs.iproute2 pkgs.wireguard-tools ];

      systemd.services.lweb-wg = {
        description = "L-Web WireGuard direct NAT-punch link (dedicated uplink)";
        wantedBy = [ "multi-user.target" ];
        after = [ "network-online.target" ];
        wants = [ "network-online.target" ];
        unitConfig.ConditionPathExists = wg.configFile;
        environment = {
          LWEB_STATE = "/var/lib/lweb";
          LWEB_RUN = "/run/lweb";
          LWEB_WG_CONFIG = wg.configFile;
        };
        path = [ pkgs.iproute2 pkgs.wireguard-tools ];
        serviceConfig = {
          Type = "notify";
          ExecStart = "${python}/bin/python3 ${mnpSrc}/lweb_wg.py";
          User = "root";
          Group = "root";
          RuntimeDirectory = [ "lweb" "netns" ];
          RuntimeDirectoryPreserve = true;
          Restart = "on-failure";
          RestartSec = 5;
          NoNewPrivileges = true;
          CapabilityBoundingSet = [ "CAP_SYS_ADMIN" "CAP_NET_ADMIN" ];
          AmbientCapabilities = [ "CAP_SYS_ADMIN" "CAP_NET_ADMIN" ];
          PrivateNetwork = false;
          PrivateTmp = true;
          ProtectHome = true;
          ProtectSystem = "strict";
          ProtectKernelTunables = true;
          ProtectKernelModules = true;
          ProtectControlGroups = true;
          LockPersonality = true;
          RestrictAddressFamilies = [ "AF_UNIX" "AF_INET" "AF_NETLINK" ];
          ReadWritePaths = [ "/var/lib/lweb" "/run/lweb" "/run/netns" ];
          TimeoutStartSec = 60;
        };
      };
    })
  ];
}
