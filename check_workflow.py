"""Optional real workflow smoke test. No secrets or generated content are printed."""
import argparse
import asyncio
import sys
from dotenv import load_dotenv
import workflow_agent as workflow


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description="Check AgentWorks configuration; --run invokes one paid workflow execution.")
    parser.add_argument("--run", action="store_true", help="Send one real content-generation request; may consume credits.")
    args = parser.parse_args()
    if not workflow.usable():
        print("Workflow URL is missing or invalid. Set ONEINFER_WORKFLOW_URL in .env.")
        return 1
    if not args.run:
        print("Workflow configuration is valid. Use --run to explicitly test one live request (may use credits).")
        return 0
    try:
        variants, _ = asyncio.run(workflow.invoke({"prompt":"Write a short professional social media text post for CruxHub Solutions. Text content only."}))
        if not variants:
            print("The workflow returned no text drafts. Inspect AgentWorks execution history.")
            return 1
        print("Workflow returned usable text drafts for:", ", ".join(variants))
        return 0
    except workflow.WorkflowError as exc:
        print(str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
