# Local control plane for the Chapter 11 labs

No scheduler, no kubelet: authority only. Put these next to `up.sh` first:

1. `kube-apiserver`, `kube-controller-manager`, `kubectl` 1.37.2 from `https://dl.k8s.io/release/v1.37.2/bin/linux/amd64/`, each checked against its `.sha256` file from the same URL.
2. etcd 3.7.3 from the etcd GitHub release (`etcd-v3.7.3-linux-amd64.tar.gz`), checked against the release `SHA256SUMS`; copy the `etcd` binary here.
3. `pki/`: a CA (`ca.crt`, `ca.key`), an admin client certificate in group `system:masters`, a kcm client certificate for user `system:kube-controller-manager`, and a service-account key pair (`sa.key`, `sa.pub`). Any openssl recipe works; nothing in the lab depends on the names inside.

Then `./up.sh` (wipes etcd and the audit log each time) and `./down.sh`. After `down.sh`, wait until no etcd or apiserver process remains before running `up.sh` again, or the port is still in use.
