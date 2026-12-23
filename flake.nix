{
  description = "L-Web server on a NixOS microVM";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/a349d4b3ce421fa2a68b233bf13609665ebf0884";
    microvm.url = "github:microvm-nix/microvm.nix/030f2256cafaefee7b3545829b563a4ac86244dc";
    microvm.inputs.nixpkgs.follows = "nixpkgs";
  };

  outputs = { self, nixpkgs, microvm }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
      pythonEnv = pkgs.python3.withPackages (ps: [ ps.pynacl ps.cryptography ]);

      lwebApp = pkgs.stdenvNoCC.mkDerivation {
        pname = "lweb-server";
        version = "0.1.0";
        src = self;
        nativeBuildInputs = [ pkgs.python3 pkgs.makeWrapper ];
        buildPhase = ''
          runHook preBuild
          python3 gen_anchors.py
          runHook postBuild
        '';
        installPhase = ''
          runHook preInstall
          mkdir -p $out/lib/lweb $out/bin
          cp *.py game_profile_v1.json anchors.bin $out/lib/lweb/
          cp -r rlink $out/lib/lweb/
          cp -r mnp $out/lib/lweb/
          makeWrapper ${pythonEnv}/bin/python $out/bin/lweb-server \
            --set PYTHONPATH "$out/lib/lweb" \
            --add-flags "$out/lib/lweb/lweb_server.py"
          runHook postInstall
        '';
      };

      lwebSystem = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = { mnpSrc = ./mnp; };
        modules = [
          microvm.nixosModules.microvm
          ./nix/mnp.nix
          ({ ... }: {
            networking.hostName = "lweb-server";
            networking.firewall.allowedTCPPorts = [ 8099 ];

            users.groups.lweb = {};
            users.users.lweb = {
              isSystemUser = true;
              group = "lweb";
            };

            environment.systemPackages = [ lwebApp ];

            systemd.tmpfiles.rules = [
              "d /etc/lweb 0700 root root - -"
            ];

            systemd.services.lweb-server = {
              description = "L-Web RP13 server";
              wantedBy = [ "multi-user.target" ];
              after = [ "network-online.target" ];
              wants = [ "network-online.target" ];
              unitConfig.ConditionPathExists = "/etc/lweb/secrets.env";
              serviceConfig = {
                ExecStart = "${lwebApp}/bin/lweb-server --anchors ${lwebApp}/lib/lweb/anchors.bin --host 0.0.0.0 --port 8099 --resource-root /var/lib/lweb";
                EnvironmentFile = "/etc/lweb/secrets.env";
                User = "lweb";
                Group = "lweb";
                StateDirectory = "lweb";
                Restart = "on-failure";
                RestartSec = 5;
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
                RestrictAddressFamilies = [ "AF_INET" "AF_INET6" "AF_UNIX" ];
                ReadWritePaths = [ "/var/lib/lweb" ];
              };
            };

            microvm.mem = 512;
            microvm.vcpu = 2;

            system.stateVersion = "25.11";
          })
        ];
      };
      lwebSystemMnpo = lwebSystem.extendModules {
        modules = [ ({ ... }: { lweb.mnpo.enable = true; }) ];
      };
      lwebSystemWg = lwebSystem.extendModules {
        modules = [ ({ ... }: { lweb.wireguard.enable = true; }) ];
      };
    in
    {
      packages.${system}.lweb-server = lwebApp;
      nixosConfigurations.lwebServer = lwebSystem;
      nixosConfigurations.lwebServerMnpo = lwebSystemMnpo;
      nixosConfigurations.lwebServerWg = lwebSystemWg;
      checks.${system} = {
        nixos-system = lwebSystem.config.system.build.toplevel;
        microvm-runner = lwebSystem.config.microvm.declaredRunner;
        nixos-mnpo-system = lwebSystemMnpo.config.system.build.toplevel;
        nixos-wg-system = lwebSystemWg.config.system.build.toplevel;
      };
    };
}
