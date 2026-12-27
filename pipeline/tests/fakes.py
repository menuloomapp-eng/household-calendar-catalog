"""In-memory stand-ins for GitHub and git, so tests never use the network."""

from __future__ import annotations

from pipeline.issues import Issue


class FakeGitHub:
    def __init__(self):
        self.issues: dict[int, dict] = {}
        self.comments: dict[int, list[str]] = {}
        self.next_number = 1

    # helpers for tests
    def add_request(self, link: str, number: int | None = None, body: str | None = None) -> int:
        number = number or self.next_number
        self.next_number = max(self.next_number, number) + 1
        if body is None:
            body = f"### Calendar link\n\n{link}\n"
        self.issues[number] = {
            "title": f"Calendar request: {link}",
            "body": body,
            "labels": ["calendar-request"],
            "state": "open",
            "reason": None,
        }
        self.comments[number] = []
        return number

    def state(self, number: int) -> str:
        return self.issues[number]["state"]

    def labels(self, number: int) -> list[str]:
        return self.issues[number]["labels"]

    def _issue(self, number: int) -> Issue:
        d = self.issues[number]
        return Issue(number=number, title=d["title"], body=d["body"], labels=list(d["labels"]))

    # GitHub interface
    def list_open_issues(self, label: str) -> list[Issue]:
        return [self._issue(n) for n, d in sorted(self.issues.items()) if d["state"] == "open" and label in d["labels"]]

    def get_issue(self, number: int) -> Issue:
        return self._issue(number)

    def list_comments(self, number: int) -> list[str]:
        return list(self.comments[number])

    def comment(self, number: int, body: str) -> None:
        self.comments[number].append(body)

    def close(self, number: int, body: str, reason: str = "completed") -> None:
        self.comment(number, body)
        self.issues[number]["state"] = "closed"
        self.issues[number]["reason"] = reason

    def add_label(self, number: int, label: str) -> None:
        if label not in self.issues[number]["labels"]:
            self.issues[number]["labels"].append(label)

    def remove_label(self, number: int, label: str) -> None:
        if label in self.issues[number]["labels"]:
            self.issues[number]["labels"].remove(label)

    def create_issue(self, title: str, body: str, labels: list[str]) -> int:
        number = self.next_number
        self.next_number += 1
        self.issues[number] = {"title": title, "body": body, "labels": list(labels), "state": "open", "reason": None}
        self.comments[number] = []
        return number

    def edit_body(self, number: int, body: str) -> None:
        self.issues[number]["body"] = body


class FakeGit:
    """Records git commands. `fail_push` makes every push fail."""

    def __init__(self, fail_push: bool = False):
        self.calls: list[list[str]] = []
        self.fail_push = fail_push
        self.commits = 0

    def __call__(self, args: list[str], check: bool = True) -> int:
        from pipeline.gitops import GitError

        self.calls.append(list(args))
        if args[0] == "diff":
            return 1  # pretend something is staged
        if args[0] == "commit":
            self.commits += 1
        if args[0] == "push" and self.fail_push:
            if check:
                raise GitError("push rejected")
            return 1
        return 0
