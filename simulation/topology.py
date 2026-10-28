"""Controllerless L2 tree: server--switch--APs, one shared IPv4 subnet."""
import ipaddress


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

    net = Mininet_wifi(controller=None, accessPoint=OVSBridgeAP,
                       allAutoAssociation=not config.get('controlled', False),
                       switch=OVSBridge, link=wmediumd, wmediumd_mode=interference)
    try:
        subnet = ipaddress.ip_network(config['subnet'])
        server = net.addHost('server', ip=f'{subnet[1]}/{subnet.prefixlen}')
        switch = net.addSwitch('s1')
        aps = [net.addAccessPoint(f'ap{i+1}', ssid=f'acn-ap{i+1}', mode='g',
                                 channel=str((1, 6, 11)[i]),
                                 position=f'{i * config["spacing_m"]},0,0',
                                 range=config['range_m']) for i in range(config['ap_count'])]
        stations = [net.addStation(f'sta{i+1}', ip=f'{subnet[i+2]}/{subnet.prefixlen}',
                                   cls=ControlledStation if config.get('controlled') else Station,
                                   position=f'0,{i},0') for i in range(config['station_count'])]
        net.setPropagationModel(model='logDistance', exp=config['propagation_exponent'])
        net.configureNodes()
        net.addLink(server, switch)
        for i, ap in enumerate(aps):
            if config.get('controlled'):
                from mininet.link import TCLink
                capacity = (config['congested_link_mbps'] if config.get('scenario') == 'congested' and i == 1
                            else config['capacity_mbps'])
                net.addLink(ap, switch, cls=TCLink, bw=capacity)
            else:
                net.addLink(ap, switch)
        net.build()
        switch.start([])
        for ap in aps:
            ap.start([])
        return net, aps, stations, server
    except BaseException:
        net.stop()
        raise
