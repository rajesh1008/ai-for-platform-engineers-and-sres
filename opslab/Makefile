.PHONY: test run-scripted run-live run-ch02c-live run-ch04 run-ch05 run-ch06 run-ch07 run-ch08 run-ch08-live run-ch09 run-ch09-live run-ch09-live2 run-ch10 run-ch10-live run-ch11 run-ch11-live run-ch12 run-ch12-live run-ch13 run-ch13-live run-ch14 run-ch14-live run-ch15 run-ch15-live run-ch16 run-ch16-live run-ch17 run-ch17-live run-ch18 run-ch18-live run-ch19 run-ch19-live run-ch20 run-ch20-live run-ch20-posthoc run-ch21 run-ch21-live run-ch21-posthoc run-ch11-local run-ch12-local run-ch13-local run-ch14-local run-ch15-local run-ch16-local run-ch17-local run-ch18-local run-ch19-local run-ch22 run-ch22-posthoc run-ch22-live run-ch23 run-ch23-posthoc run-ch23-live run-ch24 run-ch24-posthoc run-ch24-live run-ch03-live run-ch06-live run-ch07-live run-ch08-ex4 run-ch09-ex1314
export TZ := Asia/Kolkata
test:
	python3 -m pytest -q
run-scripted:
	PYTHONPATH=src python3 -m opslab.cli --scripted
# Live run: needs ANTHROPIC_API_KEY in the environment. Never echo it.
run-live:
	set -a; . ../../00-plan/.anthropic.env; set +a; PYTHONPATH=src python3 -m opslab.cli
run-ch01b:
	set -a; . ../../00-plan/.anthropic.env; set +a; PYTHONPATH=src python3 -m opslab.ch01b --mode baseline --runs 5; PYTHONPATH=src python3 -m opslab.ch01b --mode upgraded-unchecked --runs 3; PYTHONPATH=src python3 -m opslab.ch01b --mode upgraded-checked --runs 3
run-ch01c:
	@set -a; . ../../00-plan/.anthropic.env; set +a; for m in approve:3 late:2 upgrade-between:2 upgrade-between-unpinned:1; do PYTHONPATH=src python3 -m opslab.ch01c --mode $${m%%:*} --runs $${m##*:}; done
run-ch01c-scripted:
	@for m in approve late upgrade-between upgrade-between-unpinned; do PYTHONPATH=src python3 -m opslab.ch01c --mode $$m --scripted; done
run-ch02a:
	PYTHONPATH=src python3 -m opslab.baseline; PYTHONPATH=src python3 -m opslab.baseline --inject closed-without-cause
run-ch02b:
	PYTHONPATH=src python3 -m opslab.ch02b
# Live: same steps with the real model in step B and G. Needs credit on the key.
run-ch02b-live:
	@set -a; . ../../00-plan/.anthropic.env; set +a; PYTHONPATH=src python3 -m opslab.ch02b --live --out ../ch02/replay-live
run-ch02c-live:
	@set -a; . ../../00-plan/.anthropic.env; set +a; PYTHONPATH=src python3 -m opslab.ch02c --k 5
run-ch03:
	PYTHONPATH=src python3 -m opslab.contract_fit
	PYTHONPATH=src python3 -m opslab.ch03
	PYTHONPATH=src python3 -m opslab.egress_fp
run-ch04:
	PYTHONPATH=src python3 -m opslab.ch04
	PYTHONPATH=src python3 -m opslab.budget_sweep
run-ch05:
	PYTHONPATH=src python3 -m opslab.ch05
	PYTHONPATH=src python3 -m opslab.ch05b
run-ch06:
	PYTHONPATH=src python3 -m opslab.ch06
run-ch07:
	PYTHONPATH=src python3 -m opslab.ch07
run-ch08:
	PYTHONPATH=src python3 -m opslab.ch08
run-ch08-ex4:
	PYTHONPATH=src python3 -m opslab.ch08_ex4
run-ch08-live:
	@set -a; . ../../00-plan/.anthropic.env; set +a; PYTHONPATH=src python3 -m opslab.ch08 --live

run-ch09:
	PYTHONPATH=src python3 -m opslab.ch09
run-ch09-live:
	@set -a; . ../../00-plan/.anthropic.env; set +a; PYTHONPATH=src python3 -m opslab.ch09 --live
run-ch09-live2:
	@set -a; . ../../00-plan/.anthropic.env; set +a; PYTHONPATH=src python3 -m opslab.ch09 --live --only D,E

run-ch09-ex1314:
	PYTHONPATH=src python3 -m opslab.ch09_ex1314 $(FILTER)

run-ch10:
	PYTHONPATH=src python3 -m opslab.ch10
run-ch10-live:
	@set -a; . ../../00-plan/.anthropic.env; set +a; PYTHONPATH=src python3 -m opslab.ch10 --live
run-ch11:
	PYTHONPATH=src python3 -m opslab.ch11
# Live: Anthropic and Gemini, same prompts and graders. Needs both keys; a refused API is recorded as not run.
run-ch11-live:
	@set -a; . ../../00-plan/.anthropic.env; . ../../00-plan/.gemini.env; set +a; PYTHONPATH=src python3 -m opslab.ch11 --live

run-ch12:
	PYTHONPATH=src python3 -m opslab.ch12

run-ch12-live:
	@set -a; . ../../00-plan/.anthropic.env; . ../../00-plan/.gemini.env; set +a; PYTHONPATH=src python3 -m opslab.ch12 --live
# Chapter 13: needs bubblewrap, the local control plane and the MCP SDK venv (/workspace/tmp-sre-book/venv13).
run-ch13:
	PYTHONPATH=src /workspace/tmp-sre-book/venv13/bin/python -m opslab.ch13
# Live: deferred until 13:30 IST 17 Nov 2026 and after the Chapter 11 and 12 live steps.
run-ch13-live:
	@set -a; . ../../00-plan/.anthropic.env; . ../../00-plan/.gemini.env; set +a; PYTHONPATH=src /workspace/tmp-sre-book/venv13/bin/python -m opslab.ch13 --live

run-ch14:
	PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch14

run-ch14-live:
	@set -a; . ../../00-plan/.anthropic.env; . ../../00-plan/.gemini.env; set +a; PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch14 --live

run-ch15:
	PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch15

run-ch15-live:
	@set -a; . ../../00-plan/.anthropic.env; . ../../00-plan/.gemini.env; set +a; PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch15 --live

run-ch16:
	PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch16

run-ch16-live:
	@set -a; . ../../00-plan/.anthropic.env; . ../../00-plan/.gemini.env; set +a; PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch16 --live

run-ch17:
	PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch17

run-ch17-live:
	@set -a; . ../../00-plan/.anthropic.env; . ../../00-plan/.gemini.env; set +a; PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch17 --live

run-ch18:
	PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch18

run-ch18-live:
	@set -a; . ../../00-plan/.anthropic.env; . ../../00-plan/.gemini.env; set +a; PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch18 --live

run-ch19:
	PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch19

run-ch19-live:
	@set -a; . ../../00-plan/.anthropic.env; . ../../00-plan/.gemini.env; set +a; PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch19 --live

run-ch20:
	PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch20

run-ch20-posthoc:
	PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch20_posthoc

run-ch20-live:
	PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch20 --live   # needs OPSLAB_LLM_BASE_URL (OpenAI-compatible) and OPSLAB_LLM_MODEL

run-ch21:
	TZ=Asia/Kolkata PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch21

run-ch21-posthoc:
	TZ=Asia/Kolkata PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch21_posthoc

run-ch21-live:
	TZ=Asia/Kolkata PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch21 --live   # needs OPSLAB_LLM_BASE_URL (OpenAI-compatible) and OPSLAB_LLM_MODEL

run-ch22:
	TZ=Asia/Kolkata PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch22

run-ch22-posthoc:
	TZ=Asia/Kolkata PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch22_posthoc

run-ch22-live:
	TZ=Asia/Kolkata PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch22 --live   # needs OPSLAB_LLM_BASE_URL (OpenAI-compatible) and OPSLAB_LLM_MODEL

run-ch23:
	TZ=Asia/Kolkata PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch23

run-ch23-posthoc:
	TZ=Asia/Kolkata PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch23_posthoc

run-ch23-live:
	TZ=Asia/Kolkata PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch23 --live   # needs OPSLAB_LLM_BASE_URL (OpenAI-compatible) and OPSLAB_LLM_MODEL

run-ch24:
	TZ=Asia/Kolkata PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch24

run-ch24-posthoc:
	TZ=Asia/Kolkata PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch24_posthoc

run-ch24-live:
	TZ=Asia/Kolkata PYTHONPATH=src /workspace/tmp-sre-book/venv14/bin/python -m opslab.live24   # needs OPSLAB_LLM_BASE_URL (OpenAI-compatible) and OPSLAB_LLM_MODEL

# Local small model (16 Nov 2026, 23:30 IST): the pending live steps of Ch 11 to Ch 19 run on a
# llama.cpp llama-server on this machine (OpenAI-compatible, no key). Start it with
# /workspace/tmp-sre-book/local-llm/serve.sh; OPSLAB_LOCAL_URL and OPSLAB_LOCAL_MODEL override the defaults.
LOCAL := OPSLAB_PROVIDERS=local PYTHONPATH=src
run-ch11-local:
	$(LOCAL) python3 -m opslab.ch11 --live
run-ch12-local:
	$(LOCAL) python3 -m opslab.ch12 --live
run-ch13-local:
	$(LOCAL) /workspace/tmp-sre-book/venv13/bin/python -m opslab.ch13 --live
run-ch14-local:
	$(LOCAL) /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch14 --live
run-ch15-local:
	$(LOCAL) /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch15 --live
run-ch16-local:
	$(LOCAL) /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch16 --live
run-ch17-local:
	$(LOCAL) /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch17 --live
run-ch18-local:
	$(LOCAL) /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch18 --live
run-ch19-local:
	$(LOCAL) /workspace/tmp-sre-book/venv14/bin/python -m opslab.ch19 --live

# Optional live replays on the local small model (24 Nov 2026). Start serve.sh first.
# DECLARED addenda were written at 05:16 IST, before the first run of these targets.
run-ch03-live:
	PYTHONPATH=src python3 -m opslab.ch03_live
run-ch06-live:
	PYTHONPATH=src python3 -m opslab.ch06_live
run-ch07-live:
	PYTHONPATH=src python3 -m opslab.ch07_live

# Appendices S and T (C046R007). run-appT needs the pinned promql-parser (pip install -e '.[appendix-t]').
run-appS:
	PYTHONPATH=src python3 -m opslab.appS
run-appT:
	PYTHONPATH=src python3 -m opslab.appT
run-appU:
	PYTHONPATH=src python3 -m opslab.appU

# Appendix V: fault-injection catalogue and game-day runner (simulated; CPU only; about 4 minutes with the descriptive S1 and S2)
run-appV:
	PYTHONPATH=src python3 -m opslab.appV


run-appW:
	PYTHONPATH=src python3 -m opslab.appW

run-appX:
	PYTHONPATH=src python3 -m opslab.appX

run-appY:
	PYTHONPATH=src python3 -m opslab.appY

run-appZ:
	PYTHONPATH=src python3 -m opslab.appZ
