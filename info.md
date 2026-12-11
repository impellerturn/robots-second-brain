## RobotsSecondBrain

RobotsSecondBrain keeps a reference floor plan for a vacuum that forgets its map. The usual robot is a Xiaomi Mi Robot V1. It runs Valetudo, firmware that publishes the current map on your network.

Install the **HACS integration**, then point it at a **Docker brain** over HTTPS (tokens required). Floor plans stay in Home Assistant; the brain is replaceable.

Map matching expects an NVIDIA GPU on the brain host. CPU-only matching works as a fallback and is slow — wire a GPU before you rely on Live matching or scans.
