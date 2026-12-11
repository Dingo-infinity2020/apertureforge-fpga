// Wire-rate and sample-processing bounds. These are estimates, not measured rates.
const lineBitsPerSecond = 100e9;
const ethernetOverhead = 14 + 4 + 8 + 12; // header, FCS, preamble/SFD, minimum IPG
const ipv4UdpOverhead = 20 + 8;
const wordBits = 512;
const iqBits = 32;

function udpProfile(ipMtu) {
  const wireBytes = ipMtu + ethernetOverhead;
  const udpBytes = ipMtu - ipv4UdpOverhead;
  const packetsPerSecond = lineBitsPerSecond / (8 * wireBytes);
  // AXI stream includes the Ethernet header, omits FCS, and starts each frame anew.
  const wordsPerFrame = Math.ceil((ipMtu + 14) * 8 / wordBits);
  return {
    ipMtu, wireBytes, udpBytes, packetsPerSecond,
    udpPayloadGbps: packetsPerSecond * udpBytes * 8 / 1e9,
    minimumAxiClockMHzAtOneWordPerCycle: packetsPerSecond * wordsPerFrame / 1e6,
  };
}

function sampleProfile(inputGbps, taps) {
  const samplesPerSecond = inputGbps * 1e9 / iqBits;
  return {
    inputGbps, taps, samplesPerSecond,
    projectedFirGMACs: samplesPerSecond * taps / 1e9,
    separateIqFirGMACs: samplesPerSecond * taps * 2 / 1e9,
    rawIqHistoryBytesFor100us: Math.round(samplesPerSecond * 1e-4 * iqBits / 8),
  };
}

console.log(JSON.stringify({
  status: 'ANALYTIC_BOUNDS',
  wire: [1500, 9000].map(udpProfile),
  current125MHzAxiGbps: wordBits * 125e6 / 1e9,
  kids: [8, 16, 32].map(taps => sampleProfile(80, taps)),
}, null, 2));
