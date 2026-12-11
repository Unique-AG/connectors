{
  description = "Connectors monorepo development environment";

  inputs = {
    nixpkgs.url = "github:nixos/nixpkgs/nixpkgs-unstable";
    flake-utils.url = "github:numtide/flake-utils";
    llm-agents.url = "github:numtide/llm-agents.nix";
  };

  outputs =
    {
      self,
      nixpkgs,
      flake-utils,
      llm-agents,
    }:
    flake-utils.lib.eachDefaultSystem (
      system:
      let
        pkgs = import nixpkgs {
          inherit system;
          config.allowUnfree = true;
        };

        lib = pkgs.lib;

        # Microsoft Dev Tunnels CLI (not in nixpkgs)
        devtunnel =
          let
            version = "1.0.1516+7e996fe917";
            platform = {
              aarch64-darwin = { name = "osx-arm64";   hash = "sha256-nxfXdt4WnutbOFTmu2Zo6eJ2xD/j4ZhskGSDsoz2pSQ="; };
              x86_64-darwin  = { name = "osx-x64";     hash = "sha256-BLWX1qoxlCs3HN71JPKEf7lUVy9zH11oas3MKYWxdwI="; };
              x86_64-linux   = { name = "linux-x64";   hash = "sha256-mRJ0btEY+ja34i1si4ykJvGt1T0xQlYw/ngIw9AV6Mo="; };
              aarch64-linux  = { name = "linux-arm64"; hash = "sha256-FSVyCu0pIEro0ToCDK8AG5YF4GRABsxQCfiam8HjNRA="; };
            }.${system} or (throw "Unsupported system: ${system}");
          in
          pkgs.stdenv.mkDerivation {
            pname = "devtunnel";
            inherit version;

            src = pkgs.fetchurl {
              url = "https://tunnelsassetsprod.blob.core.windows.net/cli/${version}/${platform.name}-devtunnel";
              hash = platform.hash;
            };

            nativeBuildInputs = lib.optionals pkgs.stdenv.isDarwin [
              pkgs.darwin.sigtool
            ];

            dontUnpack = true;

            installPhase = ''
              mkdir -p $out/bin
              cp $src $out/bin/devtunnel
              chmod 755 $out/bin/devtunnel
            '' + lib.optionalString pkgs.stdenv.isDarwin ''
              codesign --force --sign - $out/bin/devtunnel
            '';

            meta = with lib; {
              description = "Microsoft Dev Tunnels CLI";
              homepage = "https://learn.microsoft.com/en-us/azure/developer/dev-tunnels/";
              license = licenses.unfree;
              platforms = [ "aarch64-darwin" "x86_64-darwin" "x86_64-linux" "aarch64-linux" ];
            };
          };

        # Shell (team preference: zsh, but any shell works with `nix develop`)
        shellPkgs = with pkgs; [
          zsh
        ];

        # Node.js development
        # turbo and biome are installed via pnpm (in package.json)
        nodePkgs = with pkgs; [
          nodejs_26 # matches the Dockerfiles and CI
          (corepack.override { nodejs-slim = pkgs.nodejs-slim_26; }) # pnpm version managed via corepack
        ];

        # Python development (services/backstop-mcp, kb-mcp, office-365-mcp)
        # uv manages the interpreter and the venv itself — see each service's .python-version
        pythonPkgs = with pkgs; [
          uv
        ];

        # Infrastructure (deploy/)
        infraPkgs = [
          devtunnel
          pkgs.terraform
          pkgs.kubectl
          pkgs.kubernetes-helm
          pkgs.azure-cli
          pkgs.powershell # office-365-mcp scripts/dogfood/admin (Teams and Exchange Online modules)
        ];

        # Utilities
        utilPkgs = with pkgs; [
          jq
          yq-go
          secretspec
          _1password-cli
          llm-agents.packages.${system}.coderabbit-cli
        ];
      in
      {
        devShells.default = pkgs.mkShell {
          buildInputs = shellPkgs ++ nodePkgs ++ pythonPkgs ++ infraPkgs ++ utilPkgs;

          shellHook = ''
            # azure-cli is a Python application, and mkShell propagates its site-packages onto
            # PYTHONPATH. Those are python3.13 packages built against a different ABI, and they
            # shadow whatever a uv venv installed — `uv run` then dies importing cryptography
            # with `symbol not found in flat namespace '_PyList_GetItemRef'`. The Python services
            # get their interpreter and packages from uv, so nothing here wants an inherited
            # PYTHONPATH.
            unset PYTHONPATH

            echo "Connectors dev environment loaded"
            echo "Node.js: $(node --version)"
            echo "pnpm: $(pnpm --version)"
            echo "uv: $(uv --version)"
          '';
        };
      }
    );
}
