import argparse
import json
from .scientific_qc import validate_observation

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("observation_id")
    parser.add_argument("--no-motion", action="store_true")
    args = parser.parse_args()
    result = validate_observation(args.observation_id, not args.no_motion)
    print(
        json.dumps(
            {
                "qc_id": result["observation_id"],
                "status": result["report"]["status"],
                "child": result["report"]["child_observation_id"],
            },
            indent=2,
        )
    )
