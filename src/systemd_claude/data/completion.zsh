#compdef systemd-claude
_systemd_claude() {
  local -a candidates
  candidates=(${(f)"$(systemd-claude complete "${(@)words[2,CURRENT]}" 2>/dev/null)"})
  candidates=("${(@)candidates//$'\t'/:}")
  if (( $#candidates )); then
    _describe 'systemd-claude' candidates
  else
    _files
  fi
}
if [[ $funcstack[1] == _systemd-claude ]]; then
  _systemd_claude "$@"
else
  compdef _systemd_claude systemd-claude
fi
