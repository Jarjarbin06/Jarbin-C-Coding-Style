# ============================================================
# Jarbin-C-Coding-Style – Makefile
# ============================================================
# Usage:
#   make install                         (venv + official addons + jccs launcher in ~/.local/bin)
#   make install-addons                  (official addons but the sample, editable, into .venv)
#   make install PREFIX=/usr/local/bin   (launcher elsewhere; may need sudo)
#   make install-bin / uninstall-bin     (launcher only)
#   make tests                           (JCCS suite only; the addon suites run with tests-addons)
#   make tests-addons                    (official addon suites only)
#   make tests-doctor-install            (opt-in: jccs doctor on each install method, offline)
#   make bench / bench-update            (benchmark workloads against tests/bench/baseline.json / write it)
#   make fuzz                            (fuzz the fixers and the formatter on mutated rule examples; SEED=, VARIANTS=)
#   make archive                         (portable archive jccs-<version>-linux-x86_64.tar.gz in dist/, tested)
# ============================================================

# ------------------------------------------------------------
# CONFIGURATION
# ------------------------------------------------------------

UV				:= uv
VENV			:= .venv
PYTHON			:= python3.12
SHELL           := /bin/bash
SCRIPT_DIR      := scripts
SCRIPT_NAME		:= Jarbin-C-Coding-Style
# Directory the `jccs` launcher is installed in (override: make install PREFIX=/usr/local/bin).
# Default: ~/.local/bin for a user, /usr/local/bin when run as root (sudo), never root's own home.
PREFIX			?= $(if $(filter 0,$(shell id -u)),/usr/local/bin,$(HOME)/.local/bin)

# Official addons of the repository (plan 18, section 3.4): every addons/jccs-<name>/ folder with a pyproject.toml.
ADDON_DIRS		:= $(patsubst %/pyproject.toml,%,$(wildcard addons/jccs-*/pyproject.toml))
# Addons installed by `make install` and `make update`: every official addon but the sample, which is only a template.
INSTALL_ADDON_DIRS	:= $(filter-out addons/jccs-sample,$(ADDON_DIRS))

# Colors (safe for most terminals)
GREEN           := \033[0;32m
YELLOW          := \033[0;33m
RED             := \033[0;31m
NC              := \033[0m

# ------------------------------------------------------------
# DEFAULT TARGET
# ------------------------------------------------------------

.DEFAULT_GOAL := install

# ------------------------------------------------------------
# PACKAGE MANAGEMENT
# ------------------------------------------------------------

install:
	@echo -e "$(YELLOW) [INSTALL] ($(SCRIPT_NAME)) Installing package$(NC)"
	@if ! command -v $(UV) >/dev/null 2>&1; then \
		echo "$(YELLOW) [INSTALL] ($(SCRIPT_NAME)) UV not found. Installing it...$(NC)"; \
		$(PYTHON) -m pip install --user uv || exit 1; \
	fi
	@$(UV) venv $(VENV)
	@$(UV) sync
	@make --no-print-directory install-addons
	@make --no-print-directory install-bin
	@echo -e "$(GREEN) [INSTALL] ($(SCRIPT_NAME)) Package installed$(NC)"

update:
	@echo -e "$(YELLOW) [INSTALL] ($(SCRIPT_NAME)) Updating package$(NC)"
	@$(UV) sync
	@make --no-print-directory install-addons
	@echo -e "$(GREEN) [INSTALL] ($(SCRIPT_NAME)) Package updated$(NC)"

uninstall:
	@echo -e "$(YELLOW) [UNINSTALL] ($(SCRIPT_NAME)) Uninstalling package$(NC)"
	@if [ -z "$(KEEP_UPDATE_NOTICE)" ] && [ -x bin/jccs ] && [ -d .venv ]; then bin/jccs init --remove-update-notice >/dev/null 2>&1 || true; fi
	@make --no-print-directory uninstall-bin
	@rm -rf .venv
	@echo -e "$(GREEN) [UNINSTALL] ($(SCRIPT_NAME)) Package uninstalled$(NC)"

reinstall:
	@echo -e "$(YELLOW) [REINSTALL] ($(SCRIPT_NAME)) Reinstalling package$(NC)"
	@make --no-print-directory uninstall install KEEP_UPDATE_NOTICE=1
	@echo -e "$(GREEN) [REINSTALL] ($(SCRIPT_NAME)) Package reinstalled$(NC)"

# `uv sync` removes packages the lock file does not list, so `install` and `update` install the addons after it.
# Editable installs follow the checkout; --no-deps because their only dependency is this checkout, already installed.
install-addons:
	@echo -e "$(YELLOW) [INSTALL] ($(SCRIPT_NAME)) Installing the official addons: $(notdir $(INSTALL_ADDON_DIRS))$(NC)"
	@$(UV) pip install --quiet --python $(VENV)/bin/python --no-deps $(foreach dir,$(INSTALL_ADDON_DIRS),--editable $(dir))
	@echo -e "$(GREEN) [INSTALL] ($(SCRIPT_NAME)) Official addons installed$(NC)"

install-bin:
	@echo -e "$(YELLOW) [INSTALL] ($(SCRIPT_NAME)) Installing the jccs launcher in $(PREFIX)$(NC)"
	@sh bin/install-launcher.sh install "$(CURDIR)" "$(PREFIX)"
	@echo -e "$(GREEN) [INSTALL] ($(SCRIPT_NAME)) Launcher installed$(NC)"

uninstall-bin:
	@echo -e "$(YELLOW) [UNINSTALL] ($(SCRIPT_NAME)) Removing the jccs launcher from $(PREFIX)$(NC)"
	@sh bin/install-launcher.sh uninstall "$(PREFIX)"
	@echo -e "$(GREEN) [UNINSTALL] ($(SCRIPT_NAME)) Launcher removed$(NC)"

# ------------------------------------------------------------
# TESTS
# ------------------------------------------------------------

tests:
	@echo -e "$(YELLOW) [TESTS] ($(SCRIPT_NAME)) Running unit tests (JarTest)$(NC)"
	@$(UV) run python -m tests
	@echo -e "$(GREEN) [TESTS] ($(SCRIPT_NAME)) Unit tests passed$(NC)"

tests-addons:
	@status=0; \
	for dir in $(ADDON_DIRS); do \
		echo -e "$(YELLOW) [TESTS] ($(SCRIPT_NAME)) Running the suite of $$dir$(NC)"; \
		if [ ! -f "$$dir/tests/__main__.py" ]; then \
			echo -e "$(RED) [TESTS] ($(SCRIPT_NAME)) $$dir has no tests/__main__.py$(NC)"; status=1; continue; \
		fi; \
		if (cd "$$dir" && PYTHONPATH="$(CURDIR)/$$dir" JCCS_ADDON_PATH="$(CURDIR)/$$dir" $(UV) run --project "$(CURDIR)" python -m tests); then \
			echo -e "$(GREEN) [TESTS] ($(SCRIPT_NAME)) Suite of $$dir passed$(NC)"; \
		else \
			echo -e "$(RED) [TESTS] ($(SCRIPT_NAME)) Suite of $$dir failed$(NC)"; status=1; \
		fi; \
	done; \
	exit $$status

tests-doctor-install:
	@echo -e "$(YELLOW) [TESTS] ($(SCRIPT_NAME)) Warming the uv cache for the doctor install matrix$(NC)"
	@warm="$$(mktemp -d)"; \
	python="$$($(UV) run python -c 'import sys; print(getattr(sys, "_base_executable", sys.executable))')"; \
	if $(UV) venv -q --python "$$python" "$$warm/venv" && $(UV) pip install -q --python "$$warm/venv/bin/python" -r pyproject.toml; then :; \
	else echo -e "$(YELLOW) [TESTS] ($(SCRIPT_NAME)) Could not warm the uv cache (offline?): the matrix uses it as it is$(NC)"; fi; \
	rm -rf "$$warm"
	@echo -e "$(YELLOW) [TESTS] ($(SCRIPT_NAME)) Running the doctor install matrix$(NC)"
	@$(UV) run python -m tests.JT.DOCTOR.JT_DOCTOR_JCCS_Install
	@echo -e "$(GREEN) [TESTS] ($(SCRIPT_NAME)) Doctor install matrix passed$(NC)"

# ------------------------------------------------------------
# BENCHMARKS AND FUZZING (plan 31)
# ------------------------------------------------------------

# Seed and variants of `make fuzz` (override: make fuzz SEED=100 VARIANTS=12).
SEED			?= 1
VARIANTS		?= 5

bench:
	@echo -e "$(YELLOW) [BENCH] ($(SCRIPT_NAME)) Running the benchmark workloads against tests/bench/baseline.json$(NC)"
	@$(UV) run python scripts/bench.py
	@echo -e "$(GREEN) [BENCH] ($(SCRIPT_NAME)) Every workload within the baseline$(NC)"

bench-update:
	@echo -e "$(YELLOW) [BENCH] ($(SCRIPT_NAME)) Writing the benchmark baseline$(NC)"
	@$(UV) run python scripts/bench.py --update

fuzz:
	@echo -e "$(YELLOW) [FUZZ] ($(SCRIPT_NAME)) Fuzzing the fixers (seed $(SEED), $(VARIANTS) variants)$(NC)"
	@$(UV) run python scripts/fuzz_fixers.py --seed $(SEED) --variants $(VARIANTS) --save
	@$(UV) run python scripts/fuzz_fixers.py --seed $(SEED) --variants $(VARIANTS) --save --format
	@echo -e "$(GREEN) [FUZZ] ($(SCRIPT_NAME)) Every variant passed$(NC)"

# Real-world corpus gate (plan 36, POLISH-09): pinned open-source projects, network needed for the first clone.
corpus:
	@echo -e "$(YELLOW) [CORPUS] ($(SCRIPT_NAME)) Checking the pinned corpus against tests/corpus/baseline.json$(NC)"
	@$(UV) run python scripts/corpus.py
	@echo -e "$(GREEN) [CORPUS] ($(SCRIPT_NAME)) No crash, no new parse error, no slow project$(NC)"

corpus-update:
	@echo -e "$(YELLOW) [CORPUS] ($(SCRIPT_NAME)) Writing the corpus baseline$(NC)"
	@$(UV) run python scripts/corpus.py --update

# Field gate (plan 37, HARDEN-49): fix the corpus projects, then compile, assembly, changed-lines and memory checks.
field:
	@echo -e "$(YELLOW) [FIELD] ($(SCRIPT_NAME)) Fixing the corpus projects and checking that they still compile$(NC)"
	@$(UV) run python scripts/field.py
	@echo -e "$(GREEN) [FIELD] ($(SCRIPT_NAME)) Every project still compiles, keeps its assembly and its memory limit$(NC)"

# ------------------------------------------------------------
# RELEASE (plan 36, POLISH-15)
# ------------------------------------------------------------

# Version and date of `make release-prepare` (make release-prepare RELEASE=3.9.0 [DATE=2026-12-23]).
RELEASE		?=
DATE		?=

release-prepare:
	@if [ -z "$(RELEASE)" ]; then echo -e "$(RED) [RELEASE] ($(SCRIPT_NAME)) Give the version: make release-prepare RELEASE=x.y.z$(NC)"; exit 2; fi
	@echo -e "$(YELLOW) [RELEASE] ($(SCRIPT_NAME)) Writing version $(RELEASE) and its CHANGELOG heading$(NC)"
	@$(UV) run python scripts/release.py prepare $(RELEASE) $(if $(DATE),--date $(DATE))
	@echo -e "$(GREEN) [RELEASE] ($(SCRIPT_NAME)) Version $(RELEASE) written: review the diff, then follow devs/RELEASING.md$(NC)"

release-check:
	@echo -e "$(YELLOW) [RELEASE] ($(SCRIPT_NAME)) Checking that pyproject.toml, sources/constants.py and VERSION agree$(NC)"
	@$(UV) run python scripts/release.py check $(RELEASE)
	@echo -e "$(GREEN) [RELEASE] ($(SCRIPT_NAME)) Versions agree$(NC)"

# ------------------------------------------------------------
# PORTABLE ARCHIVE (plan 33)
# ------------------------------------------------------------

# CPython embedded in the archive (override: make archive ARCHIVE_PYTHON=3.14).
ARCHIVE_PYTHON	?= 3.15

archive:
	@echo -e "$(YELLOW) [ARCHIVE] ($(SCRIPT_NAME)) Building and testing the portable archive (CPython $(ARCHIVE_PYTHON))$(NC)"
	@$(UV) run python scripts/build_archive.py --python $(ARCHIVE_PYTHON) --out dist --test
	@echo -e "$(GREEN) [ARCHIVE] ($(SCRIPT_NAME)) Archive built and tested in dist/$(NC)"

# ------------------------------------------------------------
# DOCUMENTATION
# ------------------------------------------------------------

docs:
	@echo -e "$(YELLOW) [DOCS] ($(SCRIPT_NAME)) Generating the reference pages of docs/$(NC)"
	@$(UV) run python scripts/generate_docs.py
	@for dir in $(ADDON_DIRS); do \
		if [ -f "$$dir/scripts/generate_docs.py" ]; then \
			echo -e "$(YELLOW) [DOCS] ($(SCRIPT_NAME)) Generating the rule pages of $$dir$(NC)"; \
			PYTHONPATH="$(CURDIR)/$$dir" $(UV) run python "$$dir/scripts/generate_docs.py" || exit 1; \
		fi; \
	done
	@echo -e "$(GREEN) [DOCS] ($(SCRIPT_NAME)) Reference pages up to date$(NC)"

# ------------------------------------------------------------
# CLEANUP
# ------------------------------------------------------------

clean:
	@echo -e "$(YELLOW) [CLEAN] ($(SCRIPT_NAME)) Removing cache, test, log and build files$(NC)"
	@find . -type d -name "__pycache__" -exec rm -frd {} +
	@rm -frd *.egg-info *.xml trace htmlcov .pytest_cache .coverage
	@echo -e "$(GREEN) [CLEAN] ($(SCRIPT_NAME)) Cleaning done$(NC)"

# ------------------------------------------------------------
# SAFETY
# ------------------------------------------------------------

.PHONY: \
	install update uninstall reinstall install-addons install-bin uninstall-bin \
	tests tests-addons tests-doctor-install bench bench-update fuzz corpus corpus-update field release-prepare release-check archive docs \
	clean
