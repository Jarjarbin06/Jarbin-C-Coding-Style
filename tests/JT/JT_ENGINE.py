from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .ENGINE.JT_ENGINE_JCCS_Plan import JTT_JCCS_ENGINE_Plan
from .ENGINE.JT_ENGINE_JCCS_Runner import JTT_JCCS_ENGINE_Runner
from .ENGINE.JT_ENGINE_JCCS_Examples import JTT_JCCS_ENGINE_Examples
from .ENGINE.JT_ENGINE_JCCS_Project import JTT_JCCS_ENGINE_Project
from .ENGINE.JT_ENGINE_JCCS_Cache import JTT_JCCS_ENGINE_Cache
from .ENGINE.JT_ENGINE_JCCS_Incremental import JTT_JCCS_ENGINE_Incremental
from .ENGINE.JT_ENGINE_JCCS_Insights import JTT_JCCS_ENGINE_Insights
from .ENGINE.JT_ENGINE_JCCS_AddonPlan import JTT_JCCS_ENGINE_AddonPlan
from .ENGINE.JT_ENGINE_JCCS_Forecast import JTT_JCCS_ENGINE_Forecast
from .ENGINE.JT_ENGINE_JCCS_Progress import JTT_JCCS_ENGINE_Progress
from .ENGINE.JT_ENGINE_JCCS_Pool import JTT_JCCS_ENGINE_Pool
from .ENGINE.JT_ENGINE_JCCS_Budget import JTT_JCCS_ENGINE_Budget
from .ENGINE.JT_ENGINE_JCCS_Memory import JTT_JCCS_ENGINE_Memory
from .ENGINE.JT_ENGINE_JCCS_Suppressions import JTT_JCCS_ENGINE_Suppressions
from .ENGINE.JT_ENGINE_JCCS_SuppressionInsights import JTT_JCCS_ENGINE_SuppressionInsights


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/engine/, sources/cache/, sources/insights/ and sources/configs/project.py.
JTT_JCCS_ENGINE: JarTest = JarTest()
JTT_JCCS_ENGINE.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE))
