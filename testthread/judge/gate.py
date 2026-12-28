from testthread.judge.errors import JudgeError


class JudgeGate:
    """Wraps the judge for one run.

    After the first judge failure, every later call fails at once with that same error,
    instead of waiting out the retries again. Make one per run.
    """

    def __init__(self, ask):
        self._ask = ask
        self._failure = None
        self.used = []  # (provider, model) of every model that answered, each listed once

    def __call__(self, prompt, api_key=None):
        if self._failure is not None:
            raise self._failure
        try:
            answer = self._ask(prompt, api_key=api_key)
        except JudgeError as err:
            self._failure = err
            raise
        model = (getattr(answer, "provider", None), getattr(answer, "model", None))
        if all(model) and model not in self.used:
            self.used.append(model)
        return answer