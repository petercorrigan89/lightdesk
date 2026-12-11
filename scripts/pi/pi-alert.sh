#!/bin/sh
# Emails Peter about the lights' health. The desk (lightdesk/health.py) calls it when a light starts dropping off the
# network or goes missing, and when it's fine again; the desk keeps it to one email per change and a few a day.
# There's no mail server on the Pi, so it goes the way the backups already reach him: through the private backup
# project on GitHub. This writes ALERT.md to that project's "alerts" branch with the Pi's backup key; the push runs
# light-alerts.yml there, which opens an issue, and GitHub emails him the issue.
#   echo "body" | sh pi-alert.sh problem|clear "Subject line"
# Exit 0 = handed to GitHub; anything else = not sent (the desk tries again later). It changes nothing in the room.
# One-time setup (no sudo): docs/reference/light-health.md.
set -eu

KIND=${1:?problem or clear}
SUBJECT=${2:?a subject line}
CLONE=${ALERTS:-$HOME/lightdesk-alerts}
KEY=${KEY:-$HOME/.ssh/lightdesk_backup}
export GIT_SSH_COMMAND="ssh -i $KEY -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20"

case "$KIND" in problem|clear) ;; *) echo "kind must be problem or clear"; exit 2 ;; esac
[ -d "$CLONE/.git" ] || { echo "no alerts folder at $CLONE"; exit 3; }
cd "$CLONE"

# Only this script writes the branch, so the Pi's copy simply follows GitHub's (a half-done earlier try is dropped).
git fetch -q origin alerts
git reset -q --hard origin/alerts

# One line only for the subject: it becomes the issue's title (and the email's).
subject=$(printf '%s' "$SUBJECT" | tr '\r\n' '  ' | cut -c1-200)
{
    printf 'kind: %s\n' "$KIND"
    printf 'subject: %s\n' "$subject"
    printf '\n'
    cat
} > ALERT.md

git add ALERT.md
git -c user.name="Light desk" -c user.email="lightdesk@lightpi.local" commit -q --allow-empty -m "$subject"
git push -q origin HEAD:alerts
echo "sent: $subject"
