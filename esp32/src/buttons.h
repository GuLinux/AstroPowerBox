#ifndef APB_BUTTONS_H
#define APB_BUTTONS_H
#include <array>
#include <ArduinoJson.h>
#include <Preferences.h>
#include "configuration.h"

// The second button is optional: define ONEBUTTON_USER_BUTTON_2 (and
// ONEBUTTON_USER_BUTTON_2_ACTIVE_HIGH if needed) in the board configuration.
#if defined(ONEBUTTON_USER_BUTTON_2) && !defined(ONEBUTTON_USER_BUTTON_1)
#error "ONEBUTTON_USER_BUTTON_2 requires ONEBUTTON_USER_BUTTON_1"
#endif

#if defined(ONEBUTTON_USER_BUTTON_2)
#define APB_BUTTONS_COUNT 2
#elif defined(ONEBUTTON_USER_BUTTON_1)
#define APB_BUTTONS_COUNT 1
#else
#define APB_BUTTONS_COUNT 0
#endif

namespace APB {
class Buttons {
public:
    static constexpr size_t MaxButtons = 2;
    static constexpr size_t Triggers = 3;
    static const std::array<const char*, Triggers> TriggerNames;

    struct Action {
        const char *id;
        const char *label;
        void (*run)();
    };
    static const Action *findAction(const char *id);

    Buttons();
    void setup();
    void tick();

    void load(Preferences &prefs);
    void save(Preferences &prefs) const;
    void loadDefaults();

    void assign(size_t button, size_t trigger, const Action &action) { assigned[button][trigger] = &action; }
    void toJson(JsonObject object) const;
private:
    std::array<std::array<const Action*, Triggers>, MaxButtons> assigned;
};
}
#endif
