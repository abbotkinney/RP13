# LWeb Android Node — first private-network milestone

The Android app embeds the repository's existing Python Resource Engine and
Resource Library using Chaquopy 16.1.0 (Python 3.11). The build uses Android
Gradle Plugin 8.7.3, Kotlin 2.0.21, and Gradle 8.9. It requires no Termux, Android Studio,
laptop, or separate computer. The host binds only to the phone's Tailscale
IPv4 address (100.64.0.0/10), not to the ordinary Wi-Fi address.

## Build and install

GitHub Actions builds the APK in `.github/workflows/android.yml`. Download
the APK artifact from a successful workflow run and install the same APK on
both phones. Keep Tailscale connected.

## First connection

1. Open LWeb Node on both phones and note each displayed Tailscale IP.
2. On phone A, tap **Start LWeb Host on This Phone**.
3. On phone B, enter phone A's Tailscale IP and tap **Check LWeb Host**.
4. A successful response contains `"service":"lweb-resource-node"` and
   `"status":"ready"`.

Either phone can host. A foreground notification indicates that the host
service is running.

## Read-only API v1

- `GET /v1/health`: service and persistent-library statistics.
- `GET /v1/catalog`: local resource manifest summaries.
- `GET /v1/resource?name=lweb%3A%2F%2Fvenice%2Fpath%2Fname`: retrieve a
  locally resolved resource body.
- `POST`, `PUT`, and `DELETE` return HTTP 405.

The Gradle build copies the existing root-level Python engine and library
modules into the embedded Python source set. There is no second implementation
of resource naming, hashes, manifests, or resolution.

## Trust boundary

This is a private-network development build, not a production security
release. The first API is read-only. Tailscale encrypts network transport and
restricts reachability to the tailnet, but the app does not yet authenticate
individual tailnet peers or independently verify publishers. The prototype
registers the `venice` namespace as an unsigned test namespace; production
must install the real namespace signature verifier. Do not store sensitive
resources in this prototype.

No Tailscale Serve, Funnel, webhook, public endpoint, RP13 opcode, or RP13
frame change is involved. Resource publication, peer authorization, automatic
replication, background restart policy, and radio bridging are not implemented.
