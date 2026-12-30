import WIFI_CONFIG
import SERVER_CONFIG

from network_manager import NetworkManager
import uasyncio
import urequests
import time
import json
import select
import plasma
from machine import Pin
from random import uniform, random, choice, randint
from math import sin
import machine
import network

VERSION = "0.3.0 - network supervision, wifi recovery, health log"
# Set how many LEDs you have
NUM_LEDS = 50
#NUM_LEDS = 100


# URL for the server hosting the config.json file
# (change this with the path to your hosted config file)
CONFIG_JSON_URL = SERVER_CONFIG.URL
CONFIG_JSON_UPDATE_INTERVAL = SERVER_CONFIG.UPDATE_INTERVAL
# the server's health endpoint lives next to config.json
HEALTH_URL = CONFIG_JSON_URL.rsplit('/', 1)[0] + '/device-health'

# set once the watchdog is armed
wdt = None


def feed_watchdog():
    if wdt is not None:
        wdt.feed()

# set up the Pico W's onboard LED
pico_led = Pin('LED', Pin.OUT)

# set up the WS2812 / NeoPixel™ LEDs
led_strip = plasma.WS2812(NUM_LEDS, color_order=plasma.COLOR_ORDER_RGB)

#COLOR_ORDER_RGB is the default
#COLOR_ORDER_RBG
#COLOR_ORDER_GRB has more green for the tree lights and the yellow for sparkles looks correct
#COLOR_ORDER_GBR sparkles seems to be blue rather than yellow
#COLOR_ORDER_BRG fire is pink with no yellow
#COLOR_ORDER_BGR


#
# Util methods
#

def _hex_to_rgb(hex):
    # converts a hex colour code into RGB
    h = hex.lstrip('#')
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return r, g, b


def rgb_to_hsv(r, g, b):
    r, g, b = r/255.0, g/255.0, b/255.0
    mx = max(r, g, b)
    mn = min(r, g, b)
    df = mx-mn
    if mx == mn:
        h = 0
    elif mx == r:
        h = (60 * ((g-b)/df) + 360) % 360
    elif mx == g:
        h = (60 * ((b-r)/df) + 120) % 360
    elif mx == b:
        h = (60 * ((r-g)/df) + 240) % 360
    if mx == 0:
        s = 0
    else:
        s = (df/mx)*100
    v = mx*100
    return h, s, v


class Health:
    """
    Supervises the connection to the config server: backs off while it is failing, reconnects Wi-Fi,
    reboots as a last resort, and keeps a small log on flash plus a best-effort report to the server.
    """

    LOG_FILE = 'health.log'
    LOG_MAX_BYTES = 4096
    LOG_MIN_INTERVAL_MS = 30000     # limit flash writes for routine events
    DEGRADED_AFTER = 3              # consecutive failures before we flag a problem
    PROBE_TIMEOUT_S = 1.5           # short timeout while degraded so a dead network can't freeze the animation
    NORMAL_TIMEOUT_S = 5
    MAX_BACKOFF_MS = 60000
    RECONNECT_MIN_MS = 30000
    RECONNECT_GIVE_UP = 10          # failed Wi-Fi reconnects before rebooting
    STACK_RESET_EVERY = 6           # re-associate Wi-Fi every N failures even if the link claims to be up
    REBOOT_AFTER_MS = 1800000       # continuous failure for this long -> reboot (frees leaked sockets etc.)

    def __init__(self):
        self.boot_ms = time.ticks_ms()
        self.failures = 0
        self.first_failure_ms = None
        self.last_error = None
        self.reconnect_failures = 0
        self.last_reconnect_ms = None
        self.slow_frames = 0
        self.max_frame_ms = 0
        self.last_log_ms = None
        self.log_size = None
        self.reset_cause = None

    @property
    def degraded(self):
        return self.failures >= self.DEGRADED_AFTER

    def uptime_s(self):
        return time.ticks_diff(time.ticks_ms(), self.boot_ms) // 1000

    def timeout_s(self):
        return self.PROBE_TIMEOUT_S if self.failures else self.NORMAL_TIMEOUT_S

    def retry_interval_ms(self, base_ms):
        if not self.failures:
            return base_ms
        return min(base_ms * (2 ** min(self.failures - 1, 5)), max(self.MAX_BACKOFF_MS, base_ms))

    def log(self, msg, force=False):
        line = f'+{self.uptime_s()}s {msg}'
        print(line)
        now = time.ticks_ms()
        if not force and self.last_log_ms is not None and time.ticks_diff(now, self.last_log_ms) < self.LOG_MIN_INTERVAL_MS:
            return
        self.last_log_ms = now
        try:
            if self.log_size is None:
                try:
                    with open(self.LOG_FILE, 'r') as f:
                        self.log_size = len(f.read())
                except OSError:
                    self.log_size = 0
            if self.log_size > self.LOG_MAX_BYTES:
                with open(self.LOG_FILE, 'r') as f:
                    keep = f.read()[-(self.LOG_MAX_BYTES // 2):]
                with open(self.LOG_FILE, 'w') as f:
                    f.write(keep)
                self.log_size = len(keep)
            with open(self.LOG_FILE, 'a') as f:
                f.write(line + '\n')
            self.log_size += len(line) + 1
        except Exception:
            pass  # logging must never break the lights

    def failed(self, err):
        now = time.ticks_ms()
        if self.failures == 0:
            self.first_failure_ms = now
        self.failures += 1
        self.last_error = str(err)
        if self.failures in (1, self.DEGRADED_AFTER, 10, 30, 100) or self.failures % 100 == 0:
            self.log(f'config fetch failed x{self.failures}: {err}', force=True)
        else:
            print(f'Config fetch failed x{self.failures}: {err}')
        if time.ticks_diff(now, self.first_failure_ms) > self.REBOOT_AFTER_MS:
            self.reboot(f'no server contact for {self.REBOOT_AFTER_MS // 60000} min')

    def succeeded(self):
        if self.failures:
            outage_s = time.ticks_diff(time.ticks_ms(), self.first_failure_ms) // 1000
            self.log(f'recovered after {self.failures} failures / {outage_s}s: {self.last_error}', force=True)
            self.failures = 0
            self.first_failure_ms = None
            self.report('recovered', outage_s=outage_s)

    def frame_time(self, ms):
        if ms > self.max_frame_ms:
            self.max_frame_ms = ms
        if ms > 3000:
            self.slow_frames += 1

    def recover_link(self):
        """Re-associate with Wi-Fi, rate limited. Returns True if the link is up afterwards."""
        now = time.ticks_ms()
        if self.last_reconnect_ms is not None and time.ticks_diff(now, self.last_reconnect_ms) < self.RECONNECT_MIN_MS:
            return False
        self.last_reconnect_ms = now
        self.log('reconnecting wifi', force=True)
        try:
            setup_wifi()
            self.reconnect_failures = 0
            self.log('wifi reconnected', force=True)
            return True
        except Exception as e:
            self.reconnect_failures += 1
            self.log(f'wifi reconnect failed x{self.reconnect_failures}: {e}', force=True)
            if self.reconnect_failures >= self.RECONNECT_GIVE_UP:
                self.reboot('wifi will not reconnect')
            return False

    def reboot(self, reason):
        self.log(f'rebooting: {reason}', force=True)
        time.sleep(0.2)
        machine.reset()

    def report(self, event, **extra):
        """Best-effort note to the server, so someone can be told. Never raises."""
        try:
            payload = {
                'event': event, 'version': VERSION, 'uptime_s': self.uptime_s(), 'failures': self.failures,
                'last_error': self.last_error, 'reset_cause': self.reset_cause,
                'slow_frames': self.slow_frames, 'max_frame_ms': self.max_frame_ms,
            }
            payload.update(extra)
            r = urequests.post(HEALTH_URL, json=payload, timeout=2)
            r.close()
        except Exception as e:
            print(f'Health report failed: {e}')


HEALTH = Health()


def download_json_file(url, timeout=5):
    # flash the onboard LED while loading the config; stay lit while the network is degraded
    pico_led.value(True)
    r = None
    try:
        # download from the server
        print(f'Requesting URL: {url}')
        r = urequests.get(url, timeout=timeout)

        # open the json data
        j = r.json()
        print('Config data obtained!')

        return j
    finally:
        # always release the socket: lwIP has very few and leaking them wedges all future downloads
        if r is not None:
            try:
                r.close()
            except Exception:
                pass
        pico_led.value(HEALTH.degraded)


def download_json_file_if_elapsed(url, last_checked, min_elapsed_time_ms, timeout=5):
    now = time.ticks_ms()
    if last_checked is None or time.ticks_diff(now, last_checked) > min_elapsed_time_ms:
        j = download_json_file(url, timeout=timeout)
        return j
    else:
        return None


def wifi_connected():
    try:
        return network.WLAN(network.STA_IF).isconnected()
    except Exception:
        return True  # can't tell, let the download decide


def fetch_config():
    """One supervised attempt to get the config from the server. Returns it, or None if that failed. Never raises."""
    if not wifi_connected():
        HEALTH.failed('wifi link down')
        HEALTH.recover_link()
        return None
    try:
        config_json = download_json_file(CONFIG_JSON_URL, timeout=HEALTH.timeout_s())
    except Exception as e:
        HEALTH.failed(e)
        if HEALTH.failures % HEALTH.STACK_RESET_EVERY == 0:
            HEALTH.recover_link()
        return None
    HEALTH.succeeded()
    return config_json
        
#
# Animation classes
#

class Animation():
    
    keep_running = True
    
    @property
    def config_key(self):
        pass

    def should_continue(self):
        return self.keep_running
    
    def stop(self):
        self.keep_running = False
        
    def start(self):
        self.keep_running = True
    
    def run(self, config):
        pass


class ErrorAnimation(Animation):
    
    @property
    def config_key(self):
        return 'error'
    
    def run(self, config):
        while True:
            for i in range(NUM_LEDS):
                led_strip.set_rgb(i, 255, 0, 0)
                time.sleep(0.02)
            for i in range(NUM_LEDS):
                led_strip.set_rgb(i, 0, 0, 0)
                
            yield


class SpookyRainbows(Animation):
    """
    Taken from: https://github.com/pimoroni/pimoroni-pico/tree/main/micropython/examples/plasma_stick
    """

    @property
    def config_key(self):
        return 'spooky_rainbows'

    def run(self, config):
        HUE_START = config.get('hue_start', 30)
        HUE_END = config.get('hue_end', 140)
        SPEED = config.get('speed', 0.3)

        distance = 0.0
        direction = SPEED
        while self.should_continue():
            for i in range(NUM_LEDS):
                # generate a triangle wave that moves up and down the LEDs
                j = max(0, 1 - abs(distance - i) / (NUM_LEDS / 3))
                hue = HUE_START + j * (HUE_END - HUE_START)

                led_strip.set_hsv(i, hue / 360, 1.0, 0.8)

            # reverse direction at the end of colour segment to avoid an abrupt change
            distance += direction
            if distance > NUM_LEDS:
                direction = - SPEED
            if distance < 0:
                direction = SPEED

            yield  # check server config file
            time.sleep(0.01)


class CheerLights(Animation):
    """
    Source: https://github.com/pimoroni/pimoroni-pico/blob/main/micropython/examples/plasma_stick/cheerlights.py
    """
    
    @property
    def config_key(self):
        return 'cheerlights'

    def run(self, config):
        '''
        This Plasma Stick example sets your LED strip to the current #cheerlights colour.
        Find out more about the Cheerlights API at https://cheerlights.com/
        '''
        URL = 'http://api.thingspeak.com/channels/1417/field/2/last.json'
        UPDATE_INTERVAL = config.get('refresh_interval', 120)  # in seconds
        UPDATE_INTERVAL_MS = UPDATE_INTERVAL * 1000
        last_checked = None
        while self.should_continue():
            # we only check if the elapsed time exceed our threshold
            try:
                cheerlights_json = download_json_file_if_elapsed(URL, last_checked, UPDATE_INTERVAL_MS, timeout=3)
            except Exception as e:
                # a network error must not escape the animation; keep the current colour and retry later
                print(f'Cheerlights download failed: {e}')
                last_checked = time.ticks_ms()
                cheerlights_json = None
            if cheerlights_json:
                last_checked = time.ticks_ms()

                # flash the onboard LED after getting data
                pico_led.value(True)
                time.sleep(0.2)
                pico_led.value(False)

                # extract hex colour from the data
                hex = cheerlights_json['field2']

                # and convert it to RGB
                r, g, b = _hex_to_rgb(hex)

                # light up the LEDs
                for i in range(NUM_LEDS):
                    led_strip.set_rgb(i, r, g, b)
                print(f'LEDs set to {hex}')

            yield  # check server config file


class Fire(Animation):
    """
    Source: https://github.com/pimoroni/pimoroni-pico/blob/main/micropython/examples/plasma_stick/fire.py
    """
    
    @property
    def config_key(self):
        return 'fire'
    
    def run(self, config):
        """
        A basic fire effect.
        """
        while self.should_continue():
            # fire effect! Random red/orange hue, full saturation, random brightness
            for i in range(NUM_LEDS):
                led_strip.set_hsv(i, uniform(0.0, 50 / 360), 1.0, random())

            yield  # check server config file

            time.sleep(0.1)


# utility class for animations which maintain "current_leds" and "target_leds" arrays
class AbstractMoveAnimation(Animation):

    # Create a list of [r, g, b] values that will hold current LED colours, for display
    current_leds = [[0] * 3 for i in range(NUM_LEDS)]

    # Create a list of [r, g, b] values that will hold target LED colours, to move towards
    target_leds = [[0] * 3 for i in range(NUM_LEDS)]

    def display_current(self):
        # paint our current LED colours to the strip
        for i in range(NUM_LEDS):
            led_strip.set_rgb(i, self.current_leds[i][0], self.current_leds[i][1], self.current_leds[i][2])

    def move_to_target(self, fade_up_speed, fade_down_speed):
        # nudge our current colours closer to the target colours
        for i in range(NUM_LEDS):
            for c in range(3):  # 3 times, for R, G & B channels
                if self.current_leds[i][c] < self.target_leds[i][c]:
                    self.current_leds[i][c] = min(self.current_leds[i][c] + fade_up_speed, self.target_leds[i][c])  # increase current, up to a maximum of target
                elif self.current_leds[i][c] > self.target_leds[i][c]:
                    self.current_leds[i][c] = max(self.current_leds[i][c] - fade_down_speed, self.target_leds[i][c])  # reduce current, down to a minimum of target


class Snow(AbstractMoveAnimation):
    """
    Source: https://github.com/pimoroni/pimoroni-pico/blob/main/micropython/examples/plasma_stick/snow.py
    """
    
    @property
    def config_key(self):
        return 'snow'
    
    def run(self, config):
        # How much snow? [bigger number = more snowflakes]
        SNOW_INTENSITY = config.get('snow_intensity', 0.0002)

        # Change RGB colours here (RGB colour picker: https://g.co/kgs/k2Egjk )
        BACKGROUND_COLOUR = config.get('background_colour', [30,50,50])
        SNOW_COLOUR = config.get('snow_colour', [240,255,255])

        # how quickly current colour changes to target colour [1 - 255]
        FADE_UP_SPEED = config.get('fade_up_speed', 255)
        FADE_DOWN_SPEED = config.get('fade_down_speed', 1)

        while self.should_continue():
            for i in range(NUM_LEDS):
                # randomly add snow
                if SNOW_INTENSITY > uniform(0, 1):
                    # set a target to start a snowflake
                    self.target_leds[i] = SNOW_COLOUR
                # slowly reset snowflake to background
                if self.current_leds[i] == self.target_leds[i]:
                    self.target_leds[i] = BACKGROUND_COLOUR
            self.move_to_target(FADE_UP_SPEED, FADE_DOWN_SPEED)   # nudge our current colours closer to the target colours
            self.display_current()  # display current colours to strip

            yield  # check server config file


class Sparkles(AbstractMoveAnimation):
    """
    Source: https://github.com/pimoroni/pimoroni-pico/blob/main/micropython/examples/plasma_stick/sparkles.py
    """
    
    @property
    def config_key(self):
        return 'sparkles'
    
    def run(self, config):
        """
        A festive sparkly effect. Play around with BACKGROUND_COLOUR and SPARKLE_COLOUR for different effects!
        """

        # How many sparkles? [bigger number = more sparkles]
        SPARKLE_INTENSITY = config.get('sparkle_intensity', 0.005)

        # Change RGB colours here (RGB colour picker: https://g.co/kgs/k2Egjk )
        BACKGROUND_COLOUR = config.get('background_colour', [50,50,0])
        SPARKLE_COLOUR = config.get('sparkle_colour', [255,255,0])

        # how quickly current colour changes to target colour [1 - 255]
        FADE_UP_SPEED = config.get('fade_up_speed', 2)
        FADE_DOWN_SPEED = config.get('fade_down_speed', 2)

        while self.should_continue():
            for i in range(NUM_LEDS):
                # randomly add sparkles
                if SPARKLE_INTENSITY > uniform(0, 1):
                    # set a target to start a sparkle
                    self.target_leds[i] = SPARKLE_COLOUR
                # for any sparkles that have achieved max sparkliness, reset them to background
                if self.current_leds[i] == self.target_leds[i]:
                    self.target_leds[i] = BACKGROUND_COLOUR
            self.move_to_target(FADE_UP_SPEED, FADE_DOWN_SPEED)   # nudge our current colours closer to the target colours
            self.display_current()  # display current colours to strip

            yield  # check server config file

        
class AlternatingBlinkies(Animation):
    """
    Source: https://github.com/pimoroni/pimoroni-pico/blob/main/micropython/examples/plasma_stick/alternating-blinkies.py
    """
    
    @property
    def config_key(self):
        return 'alternating_blinkies'
    
    def run(self, config):
        """
        This super simple example sets up two alternating colours, great for festive lights!
        """

        # Pick two hues from the colour wheel (from 0-360°, try https://www.cssscript.com/demo/hsv-hsl-color-wheel-picker-reinvented/ )
        HUE_1 = config.get('hue1', 40)
        HUE_2 = config.get('hue2', 205)

        # Set up brightness (between 0 and 1)
        BRIGHTNESS = config.get('brightness', 0.5)

        # Set up speed (wait time between colour changes, in seconds)
        SPEED = config.get('speed', 1)

        while self.should_continue():
            for i in range(NUM_LEDS):
                # the if statements below use a modulo operation to identify the even and odd numbered LEDs
                if (i % 2) == 0:
                    led_strip.set_hsv(i, HUE_1 / 360, 1.0, BRIGHTNESS)
                else:
                    led_strip.set_hsv(i, HUE_2 / 360, 1.0, BRIGHTNESS)
            time.sleep(SPEED)

            for i in range(NUM_LEDS):
                if (i % 2) == 0:
                    led_strip.set_hsv(i, HUE_2 / 360, 1.0, BRIGHTNESS)
                else:
                    led_strip.set_hsv(i, HUE_1 / 360, 1.0, BRIGHTNESS)
            time.sleep(SPEED)
            yield  # check server config file


class Pulse(Animation):
    """
    Source: https://github.com/pimoroni/pimoroni-pico/blob/main/micropython/examples/plasma_stick/pulse.py
    """
    
    @property
    def config_key(self):
        return 'pulse'
    
    def run(self, config):
        """
        Simple pulsing effect generated using a sine wave.
        """

        # we're using HSV colours in this example - find more at https://colorpicker.me/
        # to convert a hue that's in degrees, divide it by 360
        COLOUR = config.get('colour', 0.5)
        
        # config properties to adjust the implementation
        ADJUST_BRIGHTNESS = config.get('adjust_brightness', False)
        ADJUST_SATURATION = config.get('adjust_saturation', False)

        offset = 0

        while self.should_continue():
            # use a sine wave to set the brightness
            for i in range(NUM_LEDS):
                led_strip.set_hsv(i, COLOUR, 1.0, sin(offset))
            offset += 0.002

            # our sine wave goes between -1.0 and 1.0 - this means the LEDs will be off half the time
            # this formula forces the brightness to be between 0.0 and 1.0
            if ADJUST_BRIGHTNESS:
                for i in range(NUM_LEDS):
                    led_strip.set_hsv(i, COLOUR, 1.0, (1 + sin(offset)) / 2)
                offset += 0.002

            # adjust the saturation instead of the brightness/value
            if ADJUST_SATURATION:
                for i in range(NUM_LEDS):
                    led_strip.set_hsv(i, COLOUR, (1 + sin(offset)) / 2, 0.8)
                offset += 0.002

            yield  # check server config file


class Rainbows(Animation):
    """
    Source: https://github.com/pimoroni/pimoroni-pico/blob/main/micropython/examples/plasma_stick/rainbows.py
    """
    
    @property
    def config_key(self):
        return 'rainbows'

    def run(self, config):
        """
        Make some rainbows!
        """

        # The SPEED that the LEDs cycle at (1 - 255)
        SPEED = config.get('speed', 20)

        # How many times the LEDs will be updated per second
        UPDATES = config.get('updates', 60)
        
        BRIGHTNESS = config.get('brightness', 100)  # 1-100

        offset = 0.0

        # Make rainbows
        while self.should_continue():
            SPEED = min(255, max(1, SPEED))
            offset += float(SPEED) / 2000.0

            for i in range(NUM_LEDS):
                hue = float(i) / NUM_LEDS
                led_strip.set_hsv(i, hue + offset, 1.0, BRIGHTNESS / 100.0)

            yield  # check server config file
            time.sleep(1.0 / UPDATES)


class Tree(Animation):
    """
    Source: https://github.com/pimoroni/pimoroni-pico/blob/main/micropython/examples/plasma_stick/tree.py
    """
    
    @property
    def config_key(self):
        return 'tree'
    
    def run(self, config):
        """
        A Christmas tree, with fairy lights!
        This will probably work better if your LEDs are in a vaguely tree shaped bottle :)
        """

        # we're using HSV colours in this example - find more at https://colorpicker.me/
        # to convert a hue that's in degrees, divide it by 360
        TREE_COLOUR = config.get('tree_colour', [0.34,1,0.6])
        LIGHT_RATIO = config.get('light_ratio', 8)
        LIGHT_COLOURS = config.get('light_colours', [ [0,1,1], [0.1,1,1], [0.6,1,1], [0.05,0.4,1] ])
        LIGHT_CHANGE_CHANCE = config.get('light_change_chance', 0.5)
    
        if config.get('error'): raise RuntimeError('error!')

        # initial setup
        for i in range(NUM_LEDS):
            if i % LIGHT_RATIO == 0:  # add an appropriate number of lights
                led_strip.set_hsv(i, *choice(LIGHT_COLOURS))  # choice randomly chooses from a list
            else:  # GREEN
                led_strip.set_hsv(i, *TREE_COLOUR)

        # animate
        while self.should_continue():
            for i in range(NUM_LEDS):
                if (i % LIGHT_RATIO == 0) and (random() < LIGHT_CHANGE_CHANCE):
                    led_strip.set_hsv(i, *choice(LIGHT_COLOURS))

            yield  # check server config file

            time.sleep(0.5)


# WiFi Setup method
def setup_wifi():
    def _wifi_status_handler(mode, status, ip):
        # reports wifi connection status
        print(mode, status, ip)
        print('Connecting to wifi...')
        # flash while connecting
        for i in range(NUM_LEDS):
            led_strip.set_rgb(i, 255, 255, 255)
            time.sleep(0.02)
        for i in range(NUM_LEDS):
            led_strip.set_rgb(i, 0, 0, 0)
            time.sleep(0.02)
        feed_watchdog()
        if status is not None:
            if status:
                print(f'Successfully connected to SSID {WIFI_CONFIG.SSID}')
            else:
                raise RuntimeError('Wifi connection failed!')

    network_manager = NetworkManager(WIFI_CONFIG.COUNTRY, status_handler=_wifi_status_handler)
    uasyncio.get_event_loop().run_until_complete(network_manager.client(WIFI_CONFIG.SSID, WIFI_CONFIG.PSK))


def load_config_file():
    try:
        # try to download the config file from the server
        config_json = download_json_file(CONFIG_JSON_URL)
        
        # save the JSON file locally (as a backup)
        with open('config.json', 'w') as file:
            json.dump(config_json, file)
            
        return config_json
            
    except Exception as e:
        print(f"Error downloading config.json from {CONFIG_JSON_URL}: {e}")
        
        # try to load the config saved locally as a backup
        config_file_names = ['config.json', 'SAMPLE_CONFIG.json']
        for file_name in config_file_names:
            try:
                with open(file_name, 'r') as file:
                    print(f'Loading config saved locally in file {file_name}')
                    return json.load(file)
            except OSError:
                pass  # ignore if file does not exist, move on to the next one
            
        raise RuntimeError(f"none of the supported config files exist: {', '.join(config_file_names)}")
        

class Shuffle(Animation):
    child = None

    @property
    def config_key(self):
        return 'shuffle'

    def stop(self):
        super().stop()
        if self.child is not None:
            self.child.stop()

    def run(self, config):
        self.child = None
        remaining = []
        previous = None
        while self.should_continue():
            if not remaining:
                remaining = list(ALL_ANIMATIONS.values())
            candidates = remaining
            if len(remaining) > 1 and previous in remaining:
                candidates = [animation for animation in remaining if animation is not previous]
            self.child = choice(candidates)
            remaining.remove(self.child)
            previous = self.child
            child_config = config.get(self.child.config_key, {})
            if not isinstance(child_config, dict):
                raise ValueError(f'config section {self.child.config_key} must be an object')
            duration = randint(60, 600)
            print(f'Shuffle: running {self.child.config_key} for {duration} seconds')
            started = time.ticks_ms()
            self.child.start()
            try:
                for _ in self.child.run(child_config):
                    yield
                    if not self.should_continue() or time.ticks_diff(time.ticks_ms(), started) >= duration * 1000:
                        break
                else:
                    if self.should_continue():
                        raise RuntimeError(f'animation {self.child.config_key} ended unexpectedly')
            except Exception:
                self.child.stop()
                self.child = None
                raise
            self.child.stop()
            self.child = None


def load_animation_from_config(config):
    if config.get('current_animation') == 'shuffle':
        return SHUFFLE_ANIMATION, config

    # if we have a saved animation, pick that
    if 'current_animation' in config and config['current_animation'] in ALL_ANIMATIONS:
        current_animation = ALL_ANIMATIONS[config['current_animation']]
    else:
        # otherwise pick one at random
        current_animation = choice(list(ALL_ANIMATIONS.values()))
        print(f"No saved animation, picked {current_animation.config_key} at random")

    if current_animation.config_key not in config:
        raise RuntimeError(f'config.json file does not contain a section for {current_animation.config_key}')
    else:
        animation_config = config[current_animation.config_key]
        
    return current_animation, animation_config


# all the animation classes, indexed by config key name
ALL_ANIMATIONS = {
    a.config_key: a
    for a in [
        # add animation classes here as needed
        SpookyRainbows(),
        CheerLights(),
        Fire(),
        Snow(),
        Sparkles(),
        AlternatingBlinkies(),
        Pulse(),
        Rainbows(),
        Tree()
        ]
    }
SHUFFLE_ANIMATION = Shuffle()

if __name__ == '__main__':
    print("")
    print("       _____              __________        ______ _____ ")
    print("_________  /______ __________  /__(_)______ ___  /___  /_")
    print("__  ___/  __/  __ `/_  ___/_  /__  /__  __ `/_  __ \  __/")
    print("_(__  )/ /_ / /_/ /_  /   _  / _  / _  /_/ /_  / / / /_  ")
    print("/____/ \__/ \__,_/ /_/    /_/  /_/  _\__, / /_/ /_/\__/  ")
    print("                                    /____/               ")
    print(f"{VERSION}")
    print("")
    
    # start updating the LED strip
    led_strip.start()

    try:
        HEALTH.reset_cause = machine.reset_cause()
    except Exception:
        pass
    HEALTH.log(f'boot {VERSION}, reset cause {HEALTH.reset_cause}', force=True)

    # first things first: we need WiFi. A router that is still starting up must not leave us dead
    # (there is no watchdog yet), so keep trying.
    wifi_attempts = 0
    while True:
        try:
            setup_wifi()
            break
        except Exception as e:
            wifi_attempts += 1
            HEALTH.log(f'wifi connect failed at boot x{wifi_attempts}: {e}', force=True)
            if wifi_attempts >= 10:
                HEALTH.reboot('wifi will not connect at boot')
            time.sleep(5)

    # load configuration file from server (or local cache if server is down)
    while True:
        try:
            config = load_config_file()
            break
        except Exception as e:
            HEALTH.log(f'no config available at boot: {e}', force=True)
            time.sleep(5)
    last_updated = time.ticks_ms()

    wdt = machine.WDT(timeout=8000)
    HEALTH.report('boot')

    # load initial animation; a broken config shows the error animation until a fixed one arrives
    try:
        current_animation, animation_config = load_animation_from_config(config)
    except Exception as e:
        HEALTH.log(f'initial config unusable: {e}', force=True)
        current_animation, animation_config = ErrorAnimation(), {}

    last_frame_ms = time.ticks_ms()

    while True:
        # loop forever and every time the animation code does a "yield", we have an opportunity to check the server's config.json file
        wdt.feed()

        current_animation.start()
        
        try:
            # start the animation, which will parse the config object
            # this might fail if the config is missing mandatory keys
            animation_iter = current_animation.run(animation_config)
            
            # loop once to trigger any errors in the run() function
            next(animation_iter)
            
        except Exception as e:
            print(f'Animation failed to run: {e}')
            current_animation = ErrorAnimation()  # run a safe default while waiting for a new, fixed config

        try:
            for _ in animation_iter:
                # inside this loop we're at a point where the animation code did a "yield"
                wdt.feed()
                now = time.ticks_ms()
                HEALTH.frame_time(time.ticks_diff(now, last_frame_ms))
                last_frame_ms = now

                # only check the server when due; while it is failing we back off instead of retrying every frame
                due_after_ms = HEALTH.retry_interval_ms(CONFIG_JSON_UPDATE_INTERVAL * 1000)
                if time.ticks_diff(now, last_updated) <= due_after_ms:
                    continue

                new_config = fetch_config()

                # remember the time we last tried (to ensure we don't try again right away)
                last_updated = time.ticks_ms()
                wdt.feed()

                # no new config (fetch failed): carry on with the existing one
                if new_config is None:
                    continue

                # then, if the data we got differs from the current config, we switch animations
                if new_config != config:
                    # first stop the current animation (this will terminate the run() loop)
                    current_animation.stop()
                    try:
                        # then load a new animation
                        current_animation, animation_config = load_animation_from_config(new_config)
                        print(f"Now running new animation {current_animation.config_key}")
                        config = new_config
                    except Exception as e:
                        # ignore errors and keep old config
                        print(f'Error initializing new animation: {e}')
                    finally:
                        break  # exit out of the run() loop and start a new animation loop
                else:
                    print('Config unchanged, keeping current animation')
        except Exception as e:
            # an animation crashed mid-run: log it and restart rather than letting the lights freeze
            HEALTH.log(f'animation {current_animation.config_key} crashed: {e}', force=True)
            time.sleep(1)







