# ============================================================
# Jarbin-C-Coding-Style – Makefile
# ============================================================
# Usage:
#   make install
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
	@echo -e "$(YELLOW) [INSTALL] ($(SCRIPT_NAME)) Installing script$(NC)"
	@if ! command -v $(UV) >/dev/null 2>&1; then \
		echo "$(YELLOW) [INSTALL] ($(SCRIPT_NAME)) UV not found. Installing it...$(NC)"; \
		$(PYTHON) -m pip install --user uv || exit 1; \
	fi
	@$(UV) venv $(VENV)
	@$(UV) sync
	@echo -e "$(GREEN) [INSTALL] ($(SCRIPT_NAME)) Script installed$(NC)"

update:
	@echo -e "$(YELLOW) [INSTALL] ($(SCRIPT_NAME)) Updating script$(NC)"
	@$(UV) sync
	@echo -e "$(GREEN) [INSTALL] ($(SCRIPT_NAME)) Script updated$(NC)"

uninstall:
	@echo -e "$(YELLOW) [UNINSTALL] ($(SCRIPT_NAME)) Uninstalling package$(NC)"
	@rm -rf .venv
	@echo -e "$(GREEN) [UNINSTALL] ($(SCRIPT_NAME)) Package uninstalled$(NC)"

reinstall:
	@echo -e "$(YELLOW) [REINSTALL] ($(SCRIPT_NAME)) Reinstalling package$(NC)"
	@make --no-print-directory uninstall install
	@echo -e "$(GREEN) [REINSTALL] ($(SCRIPT_NAME)) Package reinstalled$(NC)"

# ------------------------------------------------------------
# TESTS
# ------------------------------------------------------------

tests:
	@echo -e "$(YELLOW) [TESTS] ($(SCRIPT_NAME)) Running unit tests (JarTest)$(NC)"
	@$(UV) run python -m tests
	@echo -e "$(GREEN) [TESTS] ($(SCRIPT_NAME)) Unit tests passed$(NC)"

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
	install update uninstall reinstall \
	tests \
	clean
