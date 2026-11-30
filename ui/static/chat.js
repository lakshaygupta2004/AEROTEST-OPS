(() => {
  const form = document.getElementById("run-chat-form");
  if (!form) return;

  const transcript = document.getElementById("chat-transcript");
  const questionInput = document.getElementById("chat-question");
  const agentSelect = document.getElementById("chat-agent");
  const status = document.getElementById("chat-status");
  const history = [];

  function addMessage(role, text) {
    const message = document.createElement("article");
    message.className = `chat-message chat-${role}`;
    const heading = document.createElement("strong");
    heading.textContent = role === "user" ? "You" : "Assistant";
    const content = document.createElement("p");
    content.textContent = text;
    message.append(heading, content);
    transcript.append(message);
    transcript.scrollTop = transcript.scrollHeight;
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = questionInput.value.trim();
    if (!question) return;

    addMessage("user", question);
    questionInput.value = "";
    status.textContent = "Thinking…";
    form.querySelector('button[type="submit"]').disabled = true;
    try {
      const response = await fetch(form.dataset.endpoint, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content,
        },
        body: JSON.stringify({
          agent: agentSelect.value,
          question,
          history: history.slice(-12),
        }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "The assistant could not answer.");
      addMessage("assistant", result.answer);
      history.push({ role: "user", content: question });
      history.push({ role: "assistant", content: result.answer });
      status.textContent = `Answered by ${result.model}.`;
    } catch (error) {
      const message = error instanceof Error ? error.message : "The assistant could not answer.";
      status.textContent = message;
    } finally {
      form.querySelector('button[type="submit"]').disabled = false;
      questionInput.focus();
    }
  });
})();
