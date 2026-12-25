class Callback:
    def __init__(self, fn): self.fn = fn
    def emit(self, *args): self.fn(*args)
