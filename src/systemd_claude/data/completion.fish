function __systemd_claude_complete
    set -l words (commandline -opc)
    set -l candidates (systemd-claude complete $words[2..] "$(commandline -ct)" 2>/dev/null)
    if set -q candidates[1]
        printf '%s\n' $candidates
    else
        __fish_complete_path (commandline -ct)
    end
end
complete -c systemd-claude -f -a '(__systemd_claude_complete)'
