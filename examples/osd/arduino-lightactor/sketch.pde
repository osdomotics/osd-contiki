/*
 * Sample arduino sketch using contiki features.
 * We turn the LED off
 * We allow read the moisture sensor
 * Unfortunately sleeping for long times in loop() isn't currently
 * possible, something turns off the CPU (including PWM outputs) if a
 * Proto-Thread is taking too long. We need to find out how to sleep in
 * a Contiki-compatible way.
 * Note that for a normal arduino sketch you won't have to include any
 * of the contiki-specific files here, the sketch should just work.
 */

extern "C" {
#include "arduino-process.h"
#include "rest-engine.h"
#include "net/netstack.h"
#include "ota-update.h"

extern resource_t res_led, res_statusled, res_switch1, res_switch2, res_output1, res_output2, res_cputemp;

uint8_t switch1_pin=16;
uint8_t switch1_status;
uint8_t switch2_pin=15;
uint8_t switch2_status;
uint8_t output1_pin=2;
uint8_t output1_status;
uint8_t output2_pin=3;
uint8_t output2_status;
uint8_t statusled_pin=17;
uint8_t statusled_status;
uint8_t led_pin=4;
uint8_t led_status;
}

void setup (void)
{
    pinMode(output1_pin, OUTPUT);
    digitalWrite(output1_pin, LOW);
    output1_status=0;

    pinMode(output2_pin, OUTPUT);
    digitalWrite(output2_pin, LOW);
    output2_status=0;

    pinMode(led_pin, OUTPUT);
    digitalWrite(led_pin, HIGH);
    led_status=0;

    pinMode(statusled_pin, OUTPUT);
    digitalWrite(statusled_pin, HIGH);
    statusled_status=0;

    pinMode(switch1_pin, INPUT);
    switch1_status = digitalRead(switch1_pin);

    pinMode(switch2_pin, INPUT);
    switch2_status = digitalRead(switch2_pin);

    // init coap resourcen
    rest_init_engine ();
    #pragma GCC diagnostic ignored "-Wwrite-strings"
    rest_activate_resource (&res_led, "a/led");
    rest_activate_resource (&res_statusled, "a/statusled");
    rest_activate_resource (&res_switch1, "s/switch/1");
    rest_activate_resource (&res_switch2, "s/switch/2");
    rest_activate_resource (&res_output1, "a/output/1");
    rest_activate_resource (&res_output2, "a/output/2");
    rest_activate_resource (&res_cputemp, "s/cputemp");
    OTA_ACTIVATE_RESOURCES();
    #pragma GCC diagnostic pop

    // uncomment if you want this node to be a routing node and set the
    // correct options in project-conf.h and contiki-conf.h
    NETSTACK_MAC.off(1);

    // uncoment if you want to set the loop interval at runtime
    //#define LOOP_INTERVAL_AFTER_INIT (60 * CLOCK_SECOND)
    //loop_periodic_set (LOOP_INTERVAL_AFTER_INIT);

    mcu_sleep_set(0);
}

void loop (void)
{
    digitalWrite (output1_pin, digitalRead (switch1_pin));
    digitalWrite (output2_pin, digitalRead (switch2_pin));
}
