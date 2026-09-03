(function () {
    "use strict";

    var floorForm = document.getElementById("intake-floor-form");
    var floorSubmitBtn = document.getElementById("floor-submit");
    var chatError = document.getElementById("chat-error");
    var chatContainer = document.getElementById("chat-container");
    var chatMessages = document.getElementById("chat-messages");
    var chatOptions = document.getElementById("chat-options");
    var replyForm = document.getElementById("chat-reply-form");
    var chatInput = document.getElementById("chat-input");
    var chatSendBtn = document.getElementById("chat-send");

    if (!floorForm) {
        return;
    }

    var conversationId = null;

    // When a reply fails to send, we hold onto it here so retrying resends
    // the *same* message with the *same* client_msg_id rather than creating
    // a new one - the server uses that id to avoid double-appending it.
    var pendingRetry = null;

    function showError(message) {
        chatError.textContent = message;
        chatError.hidden = false;
    }

    function clearError() {
        chatError.hidden = true;
        chatError.textContent = "";
    }

    function makeClientMsgId() {
        if (window.crypto && window.crypto.randomUUID) {
            return window.crypto.randomUUID();
        }
        return "msg-" + Date.now() + "-" + Math.random().toString(16).slice(2);
    }

    // -- The sector picker drives the software tick boxes ---------------------
    //
    // Every sector's boxes are already in the page, hidden and disabled. This
    // shows the group matching the chosen sector and enables just those.
    //
    // Disabled matters as much as hidden: FormData skips disabled inputs, so a
    // box ticked under "Trades", then abandoned when the visitor switches to
    // "Recruitment", cannot ride along invisibly in the submission. Hiding
    // alone would not stop that - a hidden checked box still submits - and the
    // enquiry would arrive saying they run ServiceM8 when they never said so.

    var industrySelect = document.getElementById("industry");
    var industryOtherGroup = document.getElementById("industry-other-group");
    var industryOtherInput = document.getElementById("industry_other");
    var softwareFieldset = document.getElementById("software-fieldset");

    function showToolsForSector(sectorValue) {
        if (!softwareFieldset) {
            return;
        }

        var groups = softwareFieldset.querySelectorAll("[data-sector]");
        var matched = false;

        Array.prototype.forEach.call(groups, function (group) {
            var isMatch = group.getAttribute("data-sector") === sectorValue;

            group.hidden = !isMatch;

            Array.prototype.forEach.call(
                group.querySelectorAll("input[type=checkbox]"),
                function (box) {
                    box.disabled = !isMatch;

                    // Leaving a stale tick behind would show it again, still
                    // ticked, if they switched back and forth - and they would
                    // have no memory of ticking it.
                    if (!isMatch) {
                        box.checked = false;
                    }
                }
            );

            if (isMatch) {
                matched = true;
            }
        });

        softwareFieldset.hidden = !matched;
    }

    if (industrySelect) {
        industrySelect.addEventListener("change", function () {
            var value = industrySelect.value;

            if (industryOtherGroup) {
                industryOtherGroup.hidden = value !== "other";

                if (value !== "other" && industryOtherInput) {
                    industryOtherInput.value = "";
                }
            }

            showToolsForSector(value);
        });

        // A browser restoring a previous choice on refresh fires no change
        // event, so run once on load or the boxes stay hidden under a filled-in
        // dropdown.
        showToolsForSector(industrySelect.value);

        if (industryOtherGroup) {
            industryOtherGroup.hidden = industrySelect.value !== "other";
        }
    }

    function appendMessage(role, text) {
        var bubble = document.createElement("div");
        bubble.className = "chat-message chat-message-" + (role === "user" ? "user" : "assistant");
        bubble.textContent = text;
        chatMessages.appendChild(bubble);
        chatMessages.scrollTop = chatMessages.scrollHeight;
    }

    function setChatLocked(locked) {
        chatInput.disabled = locked;
        chatSendBtn.disabled = locked;
    }

    function clearOptions() {
        chatOptions.innerHTML = "";
    }

    function renderOptions(options) {
        clearOptions();

        if (!options || !options.length) {
            return;
        }

        options.forEach(function (optionText) {
            var btn = document.createElement("button");
            btn.type = "button";
            btn.className = "chat-option-btn";
            btn.textContent = optionText;
            btn.addEventListener("click", function () {
                if (chatInput.disabled) {
                    return;
                }
                clearOptions();
                appendMessage("user", optionText);
                sendReply(optionText, makeClientMsgId());
            });
            chatOptions.appendChild(btn);
        });
    }

    function collectFloorData() {
        var formData = new FormData(floorForm);
        var data = {};

        formData.forEach(function (value, key) {
            // Handled separately below: a checkbox, and a group of checkboxes
            // sharing one name. Assigning them here would keep only the last
            // ticked box and throw the rest away.
            if (key === "call_consent" || key === "current_software") {
                return;
            }
            data[key] = value;
        });

        data.call_consent = floorForm.querySelector("#call_consent").checked;
        data.current_software = formData.getAll("current_software");

        return data;
    }

    floorForm.addEventListener("submit", function (event) {
        event.preventDefault();
        clearError();

        floorSubmitBtn.disabled = true;

        fetch("/contact/start", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(collectFloorData()),
        })
            .then(function (response) {
                return response.json().then(function (payload) {
                    return { ok: response.ok, payload: payload };
                });
            })
            .then(function (result) {
                if (!result.ok) {
                    showError(result.payload.message || "Something went wrong. Please try again.");
                    floorSubmitBtn.disabled = false;
                    return;
                }

                if (!result.payload.conversation_id) {
                    // Honeypot tripped - accepted silently, nothing more happens.
                    return;
                }

                conversationId = result.payload.conversation_id;

                floorForm.hidden = true;
                chatContainer.hidden = false;

                appendMessage("assistant", result.payload.reply);
                renderOptions(result.payload.options);
                chatInput.focus();
            })
            .catch(function () {
                showError("Something went wrong reaching the server. Please try again.");
                floorSubmitBtn.disabled = false;
            });
    });

    function sendReply(message, clientMsgId) {
        setChatLocked(true);
        clearError();
        clearOptions();

        fetch("/contact/chat/" + conversationId + "/reply", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message: message, client_msg_id: clientMsgId }),
        })
            .then(function (response) {
                return response.json().then(function (payload) {
                    return { ok: response.ok, payload: payload };
                });
            })
            .then(function (result) {
                if (!result.ok) {
                    pendingRetry = { message: message, clientMsgId: clientMsgId };
                    showError(
                        (result.payload && result.payload.message) ||
                            "Something went wrong. Click Send to try that again."
                    );
                    chatSendBtn.textContent = "Retry";
                    setChatLocked(false);
                    chatInput.disabled = true;
                    return;
                }

                pendingRetry = null;
                chatSendBtn.textContent = "Send";
                appendMessage("assistant", result.payload.reply);

                if (result.payload.done) {
                    setChatLocked(true);
                    chatInput.placeholder = "This conversation has ended - thank you.";
                } else {
                    setChatLocked(false);
                    chatInput.value = "";
                    renderOptions(result.payload.options);
                    chatInput.focus();
                }
            })
            .catch(function () {
                pendingRetry = { message: message, clientMsgId: clientMsgId };
                showError("Something went wrong reaching the server. Click Send to try that again.");
                chatSendBtn.textContent = "Retry";
                setChatLocked(false);
                chatInput.disabled = true;
            });
    }

    replyForm.addEventListener("submit", function (event) {
        event.preventDefault();

        if (!conversationId) {
            return;
        }

        if (pendingRetry) {
            sendReply(pendingRetry.message, pendingRetry.clientMsgId);
            return;
        }

        var message = chatInput.value.trim();

        if (!message) {
            return;
        }

        appendMessage("user", message);
        chatInput.value = "";

        sendReply(message, makeClientMsgId());
    });
})();
