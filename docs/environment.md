> Historical onboarding record. For the current native Linux Mint workflow,
> use [HOW_TO_RUN.md](../HOW_TO_RUN.md). The project now includes later-phase
> source; real-host validation is still pending.

# Environment and Phase 1 acceptance

## Current cloud machine (observed)

- Debian GNU/Linux 13, Python 3.12.14, kernel 6.18.55.
- Non-root user, empty capability bounding set, `no-new-privileges` enabled.
- No `/lib/modules`, no loaded `mac80211_hwsim`.
- Mininet, Mininet-WiFi, wmediumd, iw, ping, iperf3, OVS, hostapd and modprobe absent.

Installing Python packages cannot provide the missing kernel privileges. This
environment supports source editing and unit tests, not Mininet-WiFi execution.
Use a full Ubuntu VM with sudo, a matching kernel module package and enough
resources (a practical starting allocation is 4 vCPUs and 4 GB RAM).

## Ubuntu installation commands (not executed here)

Ubuntu 24.04 is a candidate platform; the inspected upstream installer includes
24.04-specific handling. Compatibility still needs validation on the target VM.
Use a dedicated VM: upstream setup installs system tools and builds dependencies.

```bash
sudo apt-get update
sudo apt-get install -y git python3-venv python3-pip iproute2 iputils-ping \
  iperf3 iw kmod openvswitch-switch linux-modules-extra-$(uname -r)
mkdir -p "$HOME/acn-deps"
cd "$HOME/acn-deps"
git clone https://github.com/intrig-unicamp/mininet-wifi.git
cd mininet-wifi
git checkout 90c2d1df56fe11aa49ef07cf86fd166e842e8761
sudo PYTHON=python3 bash util/install.sh -Wlnfv
sudo modprobe mac80211_hwsim
sudo systemctl start openvswitch-switch
```

The kernel package above applies to Ubuntu generic kernels; if it is unavailable,
install a supported generic Ubuntu kernel and its matching modules and reboot.
Do not disable package-signature, TLS or checksum checks. Inspect upstream installer
output and resolve failures before attempting the topology. The upstream installer
fetches additional dependencies; pinning this source commit alone does not pin all
transitive system/build dependencies. Record installed versions and dependency SHAs
on the successful VM before final experiments.

APIs were checked against the above commit's `examples/handover.py`,
`examples/wmediumd_interference.py`, `mn_wifi/node.py` (`setPosition`,
`setAssociation`, `OVSBridgeAP`) and `mn_wifi/net.py`. Source inspection does not
substitute for runtime validation.

## Run in order

From the ACN-EL checkout on the VM, use system Python for the emulator because
the upstream installer installs its modules for that interpreter:

```bash
bash scripts/setup-dev.sh
sudo python3 -m simulation.preflight
sudo python3 -m simulation.runner --config configs/basic.json \
  --output experiments/results/basic-001
# Only after the basic runner exits 0 and summary.json says passed: true:
sudo python3 -m simulation.runner --config configs/expanded.json \
  --output experiments/results/expanded-001
```

Required: preflight, basic and expanded acceptance runs. Optional: Wireshark
inspection. No dashboard is involved. Inspect `samples.jsonl`, both iperf logs and
`summary.json`; retain failed results, use a fresh directory for every retry.

If Python imports fail under sudo, verify `sudo python3 -c 'import mn_wifi, mininet'`
and the interpreter used during installation. If OVS fails, inspect its service
and `sudo ovs-vsctl show`. For association failures, inspect raw BSSIDs, RSSI,
positions, hostapd output and whether adjacent APs remain in range. Do not convert
failure into a passing result by substituting fabricated metrics.

Normal runs clean up their own network. After a forcibly killed experiment,
`sudo mn -c` is a manual recovery command **only on a dedicated idle VM**; it can
disrupt unrelated Mininet networks. No privileged commands are launched by HTTP.

## Resuming the project

Provide execution on a VM that passes preflight, run the basic acceptance test,
and debug observed failures there before proceeding to Phase 2. A saved cloud
configuration cannot add kernel capabilities to this machine. Cloud publication
does not establish emulator readiness or replace the VM acceptance test.
