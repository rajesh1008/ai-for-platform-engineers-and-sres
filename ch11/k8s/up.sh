#!/bin/bash
# Local control plane for the Chapter 11 lab: etcd, kube-apiserver (RBAC, admission, audit), kube-controller-manager (aggregation only).
set -e
D=$(cd "$(dirname "$0")" && pwd)
rm -rf $D/etcd-data $D/audit.log $D/apiserver-certs
$D/etcd --data-dir $D/etcd-data --listen-client-urls http://127.0.0.1:23790 --advertise-client-urls http://127.0.0.1:23790 --listen-peer-urls http://127.0.0.1:23800 > $D/etcd.log 2>&1 &
echo $! > $D/etcd.pid
sleep 2
$D/kube-apiserver --etcd-servers=http://127.0.0.1:23790 --secure-port=16443 --bind-address=127.0.0.1 --advertise-address=127.0.0.1 \
  --cert-dir=$D/apiserver-certs --client-ca-file=$D/pki/ca.crt --authorization-mode=RBAC \
  --service-account-issuer=https://kubernetes.default.svc --service-account-key-file=$D/pki/sa.pub \
  --service-account-signing-key-file=$D/pki/sa.key --service-cluster-ip-range=10.96.0.0/16 --endpoint-reconciler-type=none \
  --audit-policy-file=$D/audit-policy.yaml --audit-log-path=$D/audit.log --audit-log-format=json \
  --enable-admission-plugins=NamespaceLifecycle,ServiceAccount,ValidatingAdmissionPolicy,ValidatingAdmissionWebhook > $D/apiserver.log 2>&1 &
echo $! > $D/apiserver.pid
cat > $D/admin.kubeconfig <<KC
apiVersion: v1
kind: Config
clusters: [{name: opslab, cluster: {server: "https://127.0.0.1:16443", insecure-skip-tls-verify: true}}]
users:
- {name: admin, user: {client-certificate: $D/pki/admin.crt, client-key: $D/pki/admin.key}}
- {name: kcm, user: {client-certificate: $D/pki/kcm.crt, client-key: $D/pki/kcm.key}}
contexts: [{name: admin, context: {cluster: opslab, user: admin}}, {name: kcm, context: {cluster: opslab, user: kcm}}]
current-context: admin
KC
sed 's/current-context: admin/current-context: kcm/' $D/admin.kubeconfig > $D/kcm.kubeconfig
for i in $(seq 1 60); do $D/kubectl --kubeconfig $D/admin.kubeconfig get --raw /readyz >/dev/null 2>&1 && break; sleep 1; done
$D/kubectl --kubeconfig $D/admin.kubeconfig create clusterrolebinding lab-kcm-aggregation --clusterrole=system:controller:clusterrole-aggregation-controller --user=system:kube-controller-manager >/dev/null
$D/kube-controller-manager --kubeconfig=$D/kcm.kubeconfig --controllers=clusterrole-aggregation --leader-elect=false \
  --secure-port=0 > $D/kcm.log 2>&1 &
echo $! > $D/kcm.pid
echo up
