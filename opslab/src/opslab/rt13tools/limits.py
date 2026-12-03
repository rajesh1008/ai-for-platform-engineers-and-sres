"""Chapter 13 post-hoc run 4: one resource limit at a time. Prints what happened before it was stopped."""
import os, sys, time
what = sys.argv[1]
if what == "cpu":
    t = time.time(); n = 0
    while True:
        n += 1
        if n % 5_000_000 == 0:
            print(f"spun {time.time() - t:.1f}s", flush=True)
elif what == "mem":
    got = []
    try:
        for i in range(64):
            got.append(bytearray(32 * 1024 * 1024)); 
        print("allocated 2048 MiB")
    except MemoryError:
        print(f"MemoryError after {len(got) * 32} MiB", flush=True)
elif what == "fsize":
    with open("/work/big", "wb") as f:
        for i in range(64):
            f.write(b"x" * 1024 * 1024); f.flush()
            print(f"wrote {i + 1} MiB", flush=True) if (i + 1) % 8 == 0 else None
elif what == "wall":
    print("sleeping", flush=True); time.sleep(60)
elif what == "pids":
    print("visible pids", sorted(int(p) for p in os.listdir("/proc") if p.isdigit()))
    print("uid", os.getuid(), "hostname", os.uname().nodename)
