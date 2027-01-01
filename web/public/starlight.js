$(document).ready(function() {
  $.getJSON("config.json", function(config_json) {
    const animationEmoji = new Map([
      ["spooky_rainbows", "👻"],
      ["cheerlights", "🍻"],
      ["fire", "🔥"],
      ["snow", "❄️"],
      ["sparkles", "✨"],
      ["alternating_blinkies", "🔁️"],
      ["pulse", "💓"],
      ["rainbows", "🌈"],
      ["tree", "🎄"],
      ["shuffle", "🔀"],
    ]);
    let $anim = $("#animation");
    $anim.empty().append(function() {
      let options = "";
      $.each(config_json, function(key, value) {
        if (key !== "current_animation") {
          const emoji = animationEmoji.get(key);
          const label = `${emoji ? emoji + " " : ""}${key.replaceAll("_", " ")}`;
          options += `<option value="${key}">${label}</option>`;
        }
      });
      if (!Object.hasOwn(config_json, "shuffle")) {
        options += "<option value=\"shuffle\">🔀 shuffle</option>";
      }
      return options;
    });
    $anim.change(function(event) {
      config_json["current_animation"] = $anim.val();
      $.ajax("/", {
        data: JSON.stringify(config_json),
        contentType: "application/json",
        type: "POST",
        success: function(response) {
          if (!!response["success"]) {
            console.log(`Config updated to ${config_json["current_animation"]}`);
            // appendAlert("Config updated to ${config_json["current_animation"]}.  The animation should change within a minute.", "success");
            Toastify({
              text: "Config updated successfully.  The animation should change within a minute",
              duration: 3000,
              close: true,
              gravity: "bottom",
              position: "right",
            }).showToast();
          } else {
            console.error("Error updating config: ", response);
            Toastify({
              text: `Problem updating with the change to ${config_json["current_animation"]}`,
              duration: 3000,
              close: true,
              gravity: "bottom",
              position: "right",
            }).showToast();
          }
        },
        error: function(xhr, error, ex) {
          console.error("Error posting config: " + error + ": " + ex);
          Toastify({
            text: "Unable to send the change",
            duration: 3000,
            close: true,
            gravity: "bottom",
            position: "right",
          }).showToast();
        },
      });
    });
    let current_animation = config_json["current_animation"];
    if (current_animation !== undefined) {
      $anim.val(current_animation);
    }

    // TODO render form to edit config values
  });
});
