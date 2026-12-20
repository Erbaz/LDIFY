import unittest
from types import SimpleNamespace

from workflow_scriber.llm import ScribeAgent


class FakeModel:
    """The piece of langchain a ScribeAgent needs: invoke(messages) -> message."""

    def __init__(self, *texts):
        self.texts = list(texts)
        self.sent = []

    def invoke(self, messages):
        self.sent.append(list(messages))
        return SimpleNamespace(content=self.texts.pop(0))


class ScribeAgentTest(unittest.TestCase):
    def setUp(self):
        self.model = FakeModel("first answer", "second answer")
        self.agent = ScribeAgent(self.model, "the extraction rules", model="fake")

    def test_it_answers_with_the_models_text(self):
        self.assertEqual(self.agent.chat("make scribbles"), "first answer")

    def test_the_system_prompt_is_sent_once_and_everything_is_kept(self):
        self.agent.chat("make scribbles")
        self.agent.chat("swap the steps")
        self.assertEqual([type(m).__name__ for m in self.agent.messages],
                         ["SystemMessage", "HumanMessage", "AIMessage", "HumanMessage",
                          "AIMessage"])
        second = self.model.sent[1]
        self.assertEqual(len(second), 4)
        self.assertEqual(second[0].content, "the extraction rules")
        self.assertEqual(second[2].content, "first answer")

    def test_it_carries_the_model_name_for_provenance(self):
        self.assertEqual(self.agent.model, "fake")


if __name__ == "__main__":
    unittest.main()
