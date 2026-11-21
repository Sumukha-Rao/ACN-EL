# The congested AP test: SSF, Adaptive, and the dashboard tables

**Can a station get a stronger Wi-Fi signal and still receive worse service?** In this test it can. A station moving toward AP2 gets closer to its radio, but packets forwarded by AP2 must share a wired link limited to 5 Mbps. The test asks whether considering that bottleneck changes which AP a station uses, and whether that choice helps its traffic reach the server.

## 1. Follow one packet through the test

A packet from STA1 travels **STA1 → wireless link → access point → wired backhaul → switch → traffic server**. An **access point (AP)** connects wireless stations to the wired network. The **backhaul** is the wired connection from an AP to the switch. A **bottleneck** is the link whose capacity limits the traffic that can get through. When more traffic arrives than a link can forward, packets can wait in a queue or be dropped.

| Default congested-test setting | What happens |
|---|---|
| Three APs | AP1, AP2 and AP3 sit at 0, 40 and 80 metres on the x-axis. Each has a configured range of 35 m. Where coverage overlaps, a station may have more than one candidate AP. |
| Five stations | STA1 pauses briefly, then moves along the APs and back at 2 m/s. STA2, STA3 and STA4 stay at their scenario positions. STA5 stays near AP2 and generates background traffic. |
| Offered load | Each ordinary station attempts to send 0.5 Mbps of UDP traffic to the server. STA5 attempts 20 Mbps. **Offered** means the rate the sender tries to inject. The receiver measures how much arrives. |
| Backhaul capacity | AP1 and AP3 each have 20 Mbps. AP2 has 5 Mbps. With STA5 on AP2, its offered traffic alone is four times AP2’s capacity. Other stations using AP2 share that link. |
| Timing | The configured measurement window is 60 s. The controller evaluates AP choices about once per second. Each station sends a ping about every 0.1 s. Network setup and report collection take additional time. |
| IP continuity | The APs share one bridged IPv4 subnet. STA1 can keep its address as it roams. A stable address makes it possible to continue a flow across APs, even if some packets are lost during the switch. |

## 2. What each policy does as STA1 approaches AP2

| Decision | Strongest Signal First (SSF) | Adaptive |
|---|---|---|
| Which APs qualify? | An AP must be in range and its modeled signal must be at least −80 dBm. | Same eligibility rule. |
| Which AP looks best? | Choose the eligible AP with the strongest modeled signal. A tie favors the current AP. | Give each AP a quality score from 0 to 100. Signal contributes 40%, estimated available bandwidth 25%, latency 20%, and loss 15%. A tie favors the current AP. |
| When can STA1 switch? | Request a switch as soon as a different eligible AP has the strongest signal at an evaluation. | With the current AP available for comparison, the best candidate must lead by **more than 10 score points**. It must stay preferable for **three consecutive evaluations**, and **five seconds** must have elapsed since the last observed association. |
| What can happen near AP2? | STA1 can choose AP2 because its signal is strongest, even while STA5 is filling its backhaul. | STA1 can stay on AP1 longer because AP2 has little estimated capacity. As STA1 moves out of range, AP1 may cease to be an option. Adaptive can still use AP2 or spend time disconnected while waiting to reconnect. |

At startup the emulator associates each station with its nearest AP and checks connectivity. The policies then control roaming. **Association** means establishing a wireless link to an AP. A **candidate** is an AP the controller is evaluating. A **handover** is an observed change from one AP to a different AP. Issuing a switch command and observing the new connection are separate steps.

### A worked decision

Suppose STA1 is on AP1 in the overlap area. The following values illustrate one evaluation. They are example inputs, not measurements from a saved experiment.

| Input for STA1 | AP1, currently connected | AP2, candidate |
|---|---:|---:|
| Modeled signal | −64 dBm | −52 dBm |
| Backhaul and other users | 20 Mbps, one other station offering 0.5 Mbps | 5 Mbps, STA5 offering 20 Mbps |
| Estimated available bandwidth for STA1 | (20 − 0.5) / 2 = 9.75 Mbps | max(0, 5 − 20) / 2 = 0 Mbps |
| Ping RTT | 10 ms | Unknown |
| Live loss input | Unknown | Unknown |
| Adaptive score, rounded | **55.0** | **42.8** |

**SSF requests AP2** because −52 dBm is stronger than −64 dBm. **Adaptive stays on AP1** because AP1 has the higher total score. AP2’s zero bandwidth estimate means the model sees no spare capacity after accounting for STA5’s offered load. STA1 could still receive a share of AP2’s actual throughput.

To reproduce the scores, convert each input to a 0–100 quality value, then take the weighted sum. Signal scales from −90 to −30 dBm and bandwidth from 0 to 20 Mbps. RTT scales in reverse from 0 to 100 ms and loss in reverse from 0 to 20%. Values outside a scale are clipped at its endpoints. Unknown inputs receive **50 quality points**. For AP1 the calculation is 0.40 × 43.3 + 0.25 × 48.75 + 0.20 × 90 + 0.15 × 50 ≈ 55.0. The controller has a measured RTT only for the current AP when ping replies are available. Live loss is unknown for every candidate, so the loss term contributes the same 7.5 points to each score. The final UDP loss results arrive later.

Three related terms explain why Adaptive may wait. **Hysteresis** is the required score margin. **Persistence** is the consecutive-evaluation requirement, which resets if the preferred candidate changes. **Cooldown** is the minimum time since the last confirmed association. These can reduce rapid switching and can also delay recovery after a link is lost.

## 3. Run the comparison in the dashboard

1. Choose **Congested AP**, **Strongest Signal First**, **5 mobile nodes**, **seed 42**, and **Scenario movement**. Start the experiment and let it complete.
2. Run **Adaptive** with the same settings. Leave the nodes on their automatic routes for both tests.
3. In **Performance comparison**, select the completed SSF and Adaptive run IDs. Check that both labels say `congested` and that the seeds and node counts match. The dashboard keeps the newest five runs across all statuses, so compare the pair before starting several more tests.
4. Read **STA1** in *Mobile nodes* for the roaming user and **STA5** for the background sender. In *Handover history*, follow STA1’s AP sequence. Then use the comparison table to see how the whole network performed.

The saved history checked on 19 November 2026 contained high-speed and overlap runs. A measured congested-policy comparison requires its own pair. One pair shows what happened on those two runs. Repeating with matched seeds shows whether the pattern recurs.

## 4. Read the Mobile nodes table

Each row is one station. The first five columns describe its latest observation. The last three summarize its traffic over the run and become available after a completed receiver report.

| Dashboard column | Meaning and how to read it |
|---|---|
| **Node** | Station identifier, such as STA1. Use this to follow the same device across the topology, tables and charts. |
| **AP** | The AP that the station’s wireless interface reported at the observation. A blank association can occur during a disconnection. |
| **IPv4** | The station interface’s network address, such as 10.0.0.2. Use the AP column to see roaming, since the IPv4 address normally stays constant. |
| **RSSI (dBm)** | Received Signal Strength Indicator for the current link, read through Linux `iw`. dBm is a logarithmic power unit relative to one milliwatt. −50 dBm is stronger than −70 dBm. The policy separately estimates candidate signals from distance and the propagation model. |
| **RTT (ms)** | Round-trip time for a ping to travel to the server and its reply to return. This cell is the mean of successful replies in the latest sampling window. Lower usually means more responsive service. A millisecond (ms) is 1/1,000 of a second. |
| **Run loss (%)** | Percentage of this station’s UDP packets that the iperf3 receiver reports lost over the flow. Lower is better. This comes from the traffic test, independently of ping. |
| **Run throughput (Mbps)** | The receiver’s measured data rate for this station. One Mbps is one million bits per second. Compare STA1 with its 0.5 Mbps offered rate and STA5 with its 20 Mbps offered rate. |
| **Run jitter (ms)** | The receiver’s estimate of variation in UDP packet transit time. Higher jitter means delivery timing varied more, which matters for voice or video even when average throughput looks acceptable. |
| **—** | The value is unavailable. Examples include a window with no ping replies, an unsupported RSSI reading, or a flow without a final report. A measured zero is displayed as 0. |

## 5. Read the Handover history table

| Dashboard column | Meaning and how to read it |
|---|---|
| **Time** | UTC timestamp when the monitor observed the change. Observations occur about once a second, so the radio may have switched between observations. |
| **Experiment** | The run ID. Use it to match an event with its policy, scenario and results. |
| **Algorithm** | The policy controlling that run, SSF or Adaptive. |
| **Node** | The station whose observed link changed. Multiple stations can generate events during the same second. |
| **From / To** | Previous and newly observed AP. A missing **From** indicates acquisition or reconnection. A missing **To** indicates disconnection. AP1 → disconnected → AP2 counts as one handover. AP1 → disconnected → AP1 counts as zero. |
| **Gap bound (ms)** | For a request confirmed on its target AP, the time from the last successful ping before the first request to the first successful ping after confirmation. It includes probe spacing and observation delay. If the endpoints are missing, the bound is unavailable. |
| **Reason** | The policy’s recorded reason for a matching request, or an observation label for a link change. A reason such as “strongest suitable modeled RSSI” explains the choice. It does not measure the cause of packet loss. |

For example, if the last reply before a request was at 12.0 s and the first reply after confirmation was at 12.8 s, the gap bound is **800 ms**. The actual wireless interruption may have occupied only part of that interval.

## 6. Read the Performance comparison table

Each policy column identifies one selected run. These values cover all participating stations, including the high-load STA5.

| Metric | How the project calculates it | What to look for |
|---|---|---|
| **Mean RTT (ms)** | Average of successful ping-reply RTTs pooled across stations and sampling windows. | Lower is generally better. A disconnected station supplies fewer replies, so read latency alongside loss. |
| **P95 RTT (ms)** | The 95th percentile of those replies, using interpolation between sorted values. Roughly 95% of successful replies were this fast or faster. | A high P95 with a low mean indicates occasional slow replies. |
| **Packet loss (%)** | Arithmetic mean of the available per-station UDP loss percentages. Each station contributes equally even though STA5 sends much more traffic. | Lower means better delivery by this measure. Inspect individual stations to locate the loss. |
| **Receiver throughput (Mbps)** | Arithmetic mean of the available per-station receiver rates. | Higher means more delivered data per station on average. Check STA1 separately because changes in STA5’s rate can shift the mean. |
| **Jitter (ms)** | Arithmetic mean of the available per-station UDP receiver jitter values. | Lower indicates steadier packet timing. |
| **Handovers** | Total observed changes between distinct APs across stations. Initial acquisitions and returns to the same AP after disconnection add zero. | Fewer can mean greater stability. They can also mean a station stayed on an overloaded AP. |
| **Ping-pong handovers** | Count of A → B → A returns within ten seconds of entering B, tracked per station. | A high count suggests frequent reversals. Check the route because a genuinely reversing station may also produce one. |
| **Probe gap bound (ms)** | Mean of the available gap bounds for counted handovers. Handovers without measurable endpoints do not enter this mean. | Lower means shorter measured gaps among those events. A dash means no usable bound. |

**How to explain a result:** “With the same seed and settings, STA1 used ___ under SSF and ___ under Adaptive. Its receiver loss changed from ___% to ___%, and its throughput changed from ___ to ___ Mbps. Across all stations, P95 RTT changed from ___ to ___ ms.” Then check whether the handover history supports the explanation. An AP choice alone cannot establish that congestion caused every observed delay.

## 7. Other terms used in the project

| Term | Meaning here |
|---|---|
| **SSID / BSSID** | The SSID is the advertised Wi-Fi network name. The BSSID identifies a particular AP radio by its link-layer address. The monitor maps observed BSSIDs to labels such as AP2. |
| **Coverage / overlap / propagation model** | Coverage is the configured radio range. Overlap means a position lies within range of multiple APs. The log-distance propagation model estimates signal weakening with distance. Its configured exponent is 3 in this test. |
| **Layer 2 / subnet / bridge** | Layer 2 handles local link delivery. A bridge forwards frames between links. All stations share the IPv4 subnet 10.0.0.0/24, allowing them to change wireless links without acquiring a new network address. |
| **UDP / TCP / ICMP** | UDP carries the offered test traffic and provides no automatic retransmission. TCP carries iperf3’s reliable control and report exchange. ICMP echo requests and replies are the ping probes used to measure RTT. |
| **Mininet-WiFi / wmediumd / Open vSwitch / tc** | Mininet-WiFi creates the emulated stations and APs. wmediumd models the wireless medium. Open vSwitch bridges traffic to the server. Linux traffic control (`tc`) enforces the backhaul rate limits. |
| **iperf3 / receiver / ping** | iperf3 sends the UDP flow and reports throughput, loss and jitter from the receiving endpoint. The server is the receiver in this test. Ping separately samples reachability and RTT. A delayed final report exchange can extend the receiver’s reporting interval. |
| **Scenario / policy / seed** | The scenario defines the workload and movement. The policy decides which AP to request. The seed initializes configured randomness. Matching seeds and settings controls the inputs, while live timing can still vary. |
| **Other scenarios** | Normal mobility gives a baseline. High-speed mobility makes STA1 move faster. Overlapping coverage moves stations near a cell boundary. Concurrent mobility moves multiple stations together through the topology. |
| **Scenario movement / interactive run** | Scenario movement follows predefined routes. A manual layout or a move/resume command marks a run interactive. Such runs can be selected for inspection. The automated benchmark excludes them from matched pairs. |
| **Worker / API / SQLite** | The local dashboard API queues requests. The privileged worker creates and controls the emulated network. SQLite stores configurations, observations, decisions, events and final results. |
| **Run status** | **Queued** awaits a worker. **Running** is in progress. **Stop requested** awaits shutdown. **Stopped** was cancelled. **Completed** has finished successfully. **Failed** records an error and may still have observations useful for diagnosis. |
| **Paired run / repetition / sample SD / n** | A benchmark pair has one completed automatic run per policy with matching configuration and seed. A repetition repeats the comparison with another seed. Sample standard deviation (SD) describes variation between runs. In exported summaries, n is the number of available values or matched differences contributing to that metric. |

### Project sources

- Scenario, movement and traffic setup: [congested configuration](../experiments/scenarios/congested.json), [station routes](../simulation/mobility.py), [emulator measurements and bandwidth estimates](../simulation/emulator.py).
- Decisions: [SSF policy](../algorithms/strongest_signal.py), [Adaptive policy](../algorithms/adaptive_handover.py), [score calculation](../algorithms/scoring.py).
- Results and labels: [analysis calculations](../experiments/analysis.py), [measurement methodology](METHODOLOGY.md), [dashboard tables](../frontend/index.html), [comparison metrics](../frontend/app.js).
