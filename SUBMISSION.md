# Guardex submission checklist

**Form:** https://docs.google.com/forms/d/e/1FAIpQLSfhaEuTaxZzv9dHut3cZqYOiiFwqQeDXMKikKbE4l7S9ikCeA/viewform

## Deliverables

- [ ] Publish the source as a **public GitHub repository**. Include [README.md](README.md), [assets.md](assets.md), and [the recovery test results](tests/recovery-results.md). Don't commit raw source videos, `recordings/`, the local demo MP4, or credentials.
- [ ] Upload the local `demo.mp4` to Drive with **Anyone with the link can view**, or to YouTube as **Unlisted**. Include the [footage credits](assets.md) in the description or link to them in the public repo. The footage edits are CC BY-SA 4.0. Don't submit the private VM or tailnet URL as the demo link.
- [ ] Put the public README URL in the **Documentation** field. The README describes the architecture, how to run the project, codec checks, and the measurement method.
- [ ] Fill in your name, application email, and WhatsApp number.
- [ ] Write the approach answer in your own words. The form asks what you tried, what you researched, and what you found hardest.
- [ ] Check all three public links in a signed-out browser, confirm the solution is your work, and submit.

## Verified facts for the form

- **System:** 16 distinct stock videos as 16 RTSP feeds (8 H.264 and 8 H.265); all 16 displayed on a 4×4 WebRTC wall.
- **Test environment:** Fedora VM with 6 vCPUs (Intel Haswell exposed to the guest), ~11 GiB RAM, and software encoding. Recording was active and two WebRTC viewers were connected for the final benchmark.
- **Total bandwidth: 14.44 Mb/s.** Sampled MediaMTX byte counters 20 seconds apart across camera ingress, both transcoder hops, and WebRTC traffic to both viewers. This is measured media-hop traffic, not NIC throughput.
- **Median latency: approximately 0.115 s.** Compared the pre-encode UTC timestamps with the VM browser clock from 48 frame samples. The direct H.264 median was ~0.084 s; the H.265-to-H.264 path median was ~0.214 s.
- **Extras:** Per-camera labels, UTC timestamps, FPS, fullscreen, live/offline state, reconnect, HTTP preview fallback, search, transport selection, and a 30-minute rolling archive with playback and MP4 downloads. VA-API support is conditional; no compatible GPU encoder device was available on the VM.
- **Recovery evidence:** In three eight-second CAM-08 stalls, the other 15 feeds kept displaying frames and all 16 recovered without refreshing the wall. CAM-08's median resume-to-first-frame time was 95 ms. This was a short stream stall test, not a process-crash test.
