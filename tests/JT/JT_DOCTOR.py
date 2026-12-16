from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .DOCTOR.JT_DOCTOR_JCCS_Faults import JTT_JCCS_DOCTOR_Faults
from .DOCTOR.JT_DOCTOR_JCCS_Contract import JTT_JCCS_DOCTOR_Contract
from .DOCTOR.JT_DOCTOR_JCCS_Coverage import JTT_JCCS_DOCTOR_Coverage


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `jccs doctor` against a sandbox machine: the fault catalogue and its coverage (plan 29).
JTT_JCCS_DOCTOR: JarTest = JarTest()
JTT_JCCS_DOCTOR.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_DOCTOR.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_DOCTOR))
