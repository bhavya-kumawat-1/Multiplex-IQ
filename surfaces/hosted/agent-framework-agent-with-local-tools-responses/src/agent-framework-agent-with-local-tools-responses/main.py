from agent_framework_foundry_hosting import ResponsesHostServer

from core.agent import create_agent


def main():
    agent = create_agent()
    server = ResponsesHostServer(agent)
    server.run()


if __name__ == "__main__":
    main()