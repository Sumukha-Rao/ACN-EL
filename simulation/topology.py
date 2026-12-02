"""Controllerless L2 tree: server--switch--APs, one shared IPv4 subnet."""
import ipaddress
import math
import re

from simulation.config import access_point_positions


def capacity(config, index):
    congested = config.get('scenario') == 'congested' and index == 1
    return config['congested_link_mbps'] if congested else config['capacity_mbps']


def backhaul_interfaces(aps, switch):
    for index, ap in enumerate(aps):
        links = ap.connectionsTo(switch)
        if not links:
            raise RuntimeError(f'Missing backhaul connection from {ap.name} to the switch')
        for ap_intf, switch_intf in links:
            yield index, ap, ap_intf, switch_intf


def shape_backhaul(aps, switch, config):
    """Rate-limit each AP<->switch link in both directions after the APs start.

    A TCLink passed to Mininet-WiFi's addLink was not enforced: stations sharing
    the 5 Mbps congested AP saw no loss while another sent 20 Mbps through it.
    """
    for index, ap, ap_intf, switch_intf in backhaul_interfaces(aps, switch):
        for node, intf in ((ap, ap_intf), (switch, switch_intf)):
            _, error, status = node.pexec(['tc', 'qdisc', 'replace', 'dev', intf.name, 'root', 'tbf',
                                           'rate', f'{capacity(config, index)}mbit',
                                           'burst', '32kb', 'latency', '100ms'])
            if status:
                raise RuntimeError(f'tc failed on {intf.name}: {error.strip()}')


def backhaul_report(net, config):
    """Read back the shaping actually installed; fail rather than run unshaped."""
    aps, switch = net.aps, net.get('s1')
    lines = []
    for index, ap, ap_intf, switch_intf in backhaul_interfaces(aps, switch):
        expected = f'rate {capacity(config, index)}Mbit'
        for node, intf in ((ap, ap_intf), (switch, switch_intf)):
            shown, error, status = node.pexec(['tc', 'qdisc', 'show', 'dev', intf.name])
            if status:
                raise RuntimeError(f'tc failed on {intf.name}: {error.strip()}')
            shown = shown.strip()
            lines.append(f'{ap.name} {intf.name}: {shown}')
            rate = re.search(r'^qdisc tbf [^\n]*\broot\b[^\n]*\brate ([\d.]+)([kmg]?)bit\b',
                             shown, re.MULTILINE | re.IGNORECASE)
            scales = {'': 1, 'k': 1000, 'm': 10**6, 'g': 10**9}
            if not rate or not math.isclose(float(rate[1]) * scales[rate[2].lower()], capacity(config, index)*10**6):
                raise RuntimeError(f'Backhaul shaping missing on {intf.name}: expected {expected}, got {shown!r}')
    return '\n'.join(lines)+'\n'


def create(config):
    # Import only after preflight so diagnostics work without Mininet installed.
    from mininet.node import OVSBridge
    from mn_wifi.node import OVSBridgeAP, Station
    from mn_wifi.net import Mininet_wifi
    from mn_wifi.link import wmediumd
    from mn_wifi.wmediumdConnector import interference

    class ControlledStation(Station):
        def configLinks(self):
            # setPosition/setAssociation call this hook. Leave association policy
            # solely to our controller; wmediumd position updates still run.
            pass

    class ControlledAP(OVSBridgeAP):
        def configLinks(self):
            # Moving an AP also calls configLinks. The controller handles handovers.
            pass

    net = Mininet_wifi(controller=None, accessPoint=ControlledAP if config.get('controlled') else OVSBridgeAP,
                       allAutoAssociation=not config.get('controlled', False),
                       switch=OVSBridge, link=wmediumd, wmediumd_mode=interference)
    try:
        subnet = ipaddress.ip_network(config['subnet'])
        server = net.addHost('server', ip=f'{subnet[1]}/{subnet.prefixlen}')
        switch = net.addSwitch('s1')
        positions = access_point_positions(config)
        aps = [net.addAccessPoint(ap_id, ssid=f'acn-{ap_id}', mode='g',
                                 channel=str((1, 6, 11)[i]),
                                 position=f'{x},{y},0',
                                 range=config['range_m'])
               for i, (ap_id, (x, y)) in enumerate(positions.items())]
        stations = [net.addStation(f'sta{i+1}', ip=f'{subnet[i+2]}/{subnet.prefixlen}',
                                   cls=ControlledStation if config.get('controlled') else Station,
                                   position=f'0,{i},{1 if config.get("controlled") else 0}')
                    for i in range(config['station_count'])]
        net.setPropagationModel(model='logDistance', exp=config['propagation_exponent'])
        net.configureNodes()
        net.addLink(server, switch)
        for ap in aps:
            net.addLink(ap, switch)
        net.build()
        switch.start([])
        for ap in aps:
            ap.start([])
        if config.get('controlled'):
            shape_backhaul(aps, switch, config)
        return net, aps, stations, server
    except BaseException:
        net.stop()
        raise
