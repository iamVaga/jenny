const form = document.getElementById("login");
const status = document.getElementById("status");
async function sessionAction(action, payload) {
  try {
    const response = await fetch(`/api/v1/${action}`, {method: "POST",
      headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    if (action === "login") location.assign("/");
    else status.textContent = "Signed out.";
  } catch (error) {
    status.textContent = error.message;
  } finally {
    form.elements.password.value = "";
  }
}
form.onsubmit = event => {
  event.preventDefault();
  sessionAction("login", Object.fromEntries(new FormData(form)));
};
document.getElementById("logout").onclick = () => sessionAction("logout", {});
