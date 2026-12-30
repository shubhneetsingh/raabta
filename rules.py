"""The owner's rule: when should the agents stop and call you?"""


def should_call_owner(task):
    """Return a short reason to stop and ask the owner, or None to let the ring go through.

    task["rings"]     rings already made in this task since you last answered or approved
                      (how many an hour is set in the app under Settings)
    task["minutes"]   minutes since the task started
    task["failures"]  calls in this task that failed or were missed
    task["repeats"]   times this exact message was already sent to the same agent in this task
    task["sender"], task["receiver"]   addresses, such as "claude" or "claude:<chat id>"
    """
    if task["failures"] >= 2:
        return f"{task['failures']} calls failed in this task"
    if task["repeats"] >= 2:
        return "the same message is about to be sent a third time"
    return None
