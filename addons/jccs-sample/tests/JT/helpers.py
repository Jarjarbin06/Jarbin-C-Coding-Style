from jarbin_toolkit_jartest import Benchmark, JarTest


# Exit code when every test passed (same value as JarTest.run).
EXIT_SUCCESS: int = 0

# Exit code when at least one assertion failed (same value as JarTest.run).
EXIT_FAILURE: int = 1

# Exit code when at least one test raised an unexpected error (same value as JarTest.run).
EXIT_CRITICAL: int = 84


def suite_exit_code(jartest: JarTest) -> int:
    """
        Exit code of a test group and of all its sub-groups (JarTest.run only looks at the tests of the group it is
        called on, so failures inside fetched sub-groups would otherwise exit with 0).

        Parameters
        ----------
        jartest : JarTest
            Test group, already run.

        Returns
        ----------
        int
            EXIT_CRITICAL if a test raised, else EXIT_FAILURE if an assertion failed, else EXIT_SUCCESS.
    """
    worst: int = EXIT_SUCCESS
    benchmark: Benchmark
    for benchmark in jartest.get_tests().values():
        if benchmark.skipped:
            continue
        if benchmark.error is not None:
            return EXIT_CRITICAL
        if any(not result.passed for result in benchmark.assertion or []):
            worst = EXIT_FAILURE
    for child in jartest.jartests.values():
        code: int = suite_exit_code(child)
        if code == EXIT_CRITICAL:
            return EXIT_CRITICAL
        worst = max(worst, code)
    return worst
