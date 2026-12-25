# shellcheck shell=bash
_systemd_claude() {
	local candidates
	candidates=$(systemd-claude complete "${COMP_WORDS[@]:1:COMP_CWORD}" 2>/dev/null | cut -f 1)
	mapfile -t COMPREPLY < <(compgen -W "$candidates" -- "${COMP_WORDS[COMP_CWORD]}")
}
complete -o default -F _systemd_claude systemd-claude
