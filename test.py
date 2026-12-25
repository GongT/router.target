from router.low import execute


def Func1() -> None:
    execute.run(["bash", "-c", "echo Hello World; exit 1"])
    raise BaseExceptionGroup("batch failed", [ValueError("bad"), KeyboardInterrupt()])


def Func2() -> None:
    Func1()


Func2()
