#include "buttons.h"
#include <Arduino.h>
#include <ArduinoLog.h>
#include <OneButton.h>
#include <wifimanager.h>

#define LOG_SCOPE "APB::Buttons - "

namespace {
const APB::Buttons::Action actions[] = {
    {"none", "Do nothing", [](){}},
    {"reconnect_wifi", "Reconnect WiFi", [](){
        Log.infoln(LOG_SCOPE "Reconnecting WiFi");
        GuLinux::WiFiManager::Instance.reconnect();
    }},
    {"restart", "Restart", [](){
        Log.infoln(LOG_SCOPE "Restarting");
        delay(2000);
        ESP.restart();
    }},
};

#if APB_BUTTONS_COUNT > 0
OneButton oneButtons[APB_BUTTONS_COUNT];

void runAssigned(void *assignedAction) {
    (*static_cast<const APB::Buttons::Action**>(assignedAction))->run();
}

void setupPin(OneButton &button, int pin, bool activeHigh) {
    button.setup(pin, activeHigh ? INPUT_PULLDOWN : INPUT_PULLUP, !activeHigh);
}
#endif

String preferencesKey(size_t button, size_t trigger) {
    return String("btn") + button + "_" + trigger;
}
}

const std::array<const char*, APB::Buttons::Triggers> APB::Buttons::TriggerNames = {"click", "double_click", "long_press"};

const APB::Buttons::Action *APB::Buttons::findAction(const char *id) {
    for(const auto &action: actions) {
        if(strcmp(action.id, id) == 0) return &action;
    }
    return nullptr;
}

APB::Buttons::Buttons() {
    loadDefaults();
}

void APB::Buttons::setup() {
#if APB_BUTTONS_COUNT > 0
    for(size_t i=0; i<APB_BUTTONS_COUNT; i++) {
        oneButtons[i].attachClick(runAssigned, &assigned[i][0]);
        oneButtons[i].attachDoubleClick(runAssigned, &assigned[i][1]);
        oneButtons[i].attachLongPressStop(runAssigned, &assigned[i][2]);
    }
    #ifdef ONEBUTTON_USER_BUTTON_1_ACTIVE_HIGH
    setupPin(oneButtons[0], ONEBUTTON_USER_BUTTON_1, true);
    #else
    setupPin(oneButtons[0], ONEBUTTON_USER_BUTTON_1, false);
    #endif
#endif
#if APB_BUTTONS_COUNT > 1
    #ifdef ONEBUTTON_USER_BUTTON_2_ACTIVE_HIGH
    setupPin(oneButtons[1], ONEBUTTON_USER_BUTTON_2, true);
    #else
    setupPin(oneButtons[1], ONEBUTTON_USER_BUTTON_2, false);
    #endif
#endif
}

void APB::Buttons::tick() {
#if APB_BUTTONS_COUNT > 0
    for(auto &button: oneButtons) button.tick();
#endif
}

void APB::Buttons::loadDefaults() {
    for(auto &button: assigned) button.fill(findAction("none"));
    assigned[0][1] = findAction("reconnect_wifi");
    assigned[0][2] = findAction("restart");
}

void APB::Buttons::load(Preferences &prefs) {
    loadDefaults();
    for(size_t i=0; i<MaxButtons; i++) {
        for(size_t trigger=0; trigger<Triggers; trigger++) {
            const Action *action = findAction(prefs.getString(preferencesKey(i, trigger).c_str(), "").c_str());
            if(action) assigned[i][trigger] = action;
        }
    }
}

void APB::Buttons::save(Preferences &prefs) const {
    for(size_t i=0; i<MaxButtons; i++) {
        for(size_t trigger=0; trigger<Triggers; trigger++) {
            prefs.putString(preferencesKey(i, trigger).c_str(), assigned[i][trigger]->id);
        }
    }
}

void APB::Buttons::toJson(JsonObject object) const {
    JsonArray buttons = object["buttons"].to<JsonArray>();
    for(size_t i=0; i<APB_BUTTONS_COUNT; i++) {
        JsonObject button = buttons.add<JsonObject>();
        button["index"] = i;
        for(size_t trigger=0; trigger<Triggers; trigger++) {
            button[TriggerNames[trigger]] = assigned[i][trigger]->id;
        }
    }
    JsonArray available = object["actions"].to<JsonArray>();
    for(const auto &action: actions) {
        JsonObject entry = available.add<JsonObject>();
        entry["id"] = action.id;
        entry["label"] = action.label;
    }
}
