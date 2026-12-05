"""CLI commands for the candidate profile."""
import argparse
import json
from .storage import initialize_profile, load_profile

def main():
    parser = argparse.ArgumentParser(description="Manage your AI Job Agent candidate profile.")
    parser.add_argument("command", choices=["init", "show", "validate"])
    args = parser.parse_args()
    if args.command == "init":
        print(f"Created profile: {initialize_profile()}")
        print("Edit data/candidate_profile.json and fill in your verified details.")
        return
    profile = load_profile()
    if args.command == "show":
        print(json.dumps(profile.model_dump(mode="json"), indent=2, ensure_ascii=False))
    else:
        print("Profile is valid.")
        print(f"Target roles: {len(profile.preferences.target_roles)}")
        print(f"Projects: {len(profile.projects)}")
        print(f"Application policy: {profile.preferences.application_policy}")

if __name__ == "__main__":
    main()
