# Shopping assistant

A local browser interface for comparing product searches on an Android phone connected over USB. Grocery searches use accessibility text first, AI text matching when configured, and local OCR when the UI text does not contain a usable matching price. Unverifiable matches are marked unknown.

## Requirements

- macOS or Linux, Python 3.10 or later, and an Android device with USB debugging enabled.
- Android Platform Tools (`adb`).
- The Python packages in `requirements.txt`. On macOS, OCR uses Apple Vision; on Linux, install Tesseract OCR with English language data.
- The shopping apps installed, signed in, and configured with a delivery address on the phone.

On macOS, install [Homebrew](https://brew.sh/) if needed, then run:

```bash
brew install android-platform-tools
```

On Debian or Ubuntu:

```bash
sudo apt update
sudo apt install android-tools-adb tesseract-ocr tesseract-ocr-eng python3-venv
```

Check the installation:

```bash
adb version
python3 --version
```

## Set up the assistant

In a terminal, go to the folder containing this README and run:

```bash
cd ~/me/projects/shopping_assistant
python3 setup.py
```

The path in `cd` is an example. If the folder is elsewhere, use its actual path instead. On Windows, the interface's virtual environment detection and screenshot-opening command need adjustment; Windows is not currently supported.

### API keys

The setup command creates the virtual environment, installs the Python dependencies, and prompts privately for the optional Gemini and Groq API keys. Press Enter to leave a key unset or retain its existing value. It stores keys in the local `.env` file, which you can also edit manually:

```text
GEMINI_API_KEY=your_gemini_key
GROQ_API_KEY=your_groq_key
```

When a UI-text price is unclear, product-result text can be sent to Groq or Gemini for matching; Gemini is tried first, followed by Groq. OCR runs locally, but OCR-extracted product-result text may also be sent for matching. Adding keys does not enable automatic restaurant selection. Never share `.env` or commit it to a repository. Environment variables with the same names can also be set before launching the program. Screenshots are not sent to either service. Product and search text sent for matching is subject to the selected provider’s data policies and may incur API charges.

## Connect the Android device

1. Enable Developer options and USB debugging in Android settings.
2. Connect the phone with a data-capable USB cable, unlock it, and accept the USB debugging authorization prompt.
3. Run `adb devices` and confirm that exactly one device shows as `device`. If it shows `unauthorized`, accept the prompt on the phone.
4. Keep the device unlocked and ensure the required apps and delivery addresses are ready. When a recognizable saved-address prompt appears, the assistant selects the first visible saved location. If it cannot identify the prompt or an address, select it on the phone; app layouts and OCR can vary.

## Start and use the UI

```bash
cd ~/me/projects/shopping_assistant
.venv/bin/python ui.py
```

The terminal prints a local URL and opens it in your browser. Select grocery apps and enter one product per line with the brand, desired variant, and size. Choose **Generate command** to copy a command or **Run** to execute it. Unverifiable grocery prices are marked unknown; guided food mode uses the reply field. Results are saved under `results/`.

The **food comparison** mode currently requires manual restaurant, coupon, and payable-price entry. The food-screen option reads the current screen locally with OCR; it does not select a restaurant. Neither food mode nor grocery mode applies coupons, adds items to carts, or places orders. Grocery totals are item-price totals and exclude delivery, fees, and checkout discounts.

## Moving to another computer

1. Copy this folder to the new computer. Do not copy `.venv` or `__pycache__`; recreate the environment using the setup steps above. `results/` can contain screenshots and address information, so copy it only if needed.
2. Install Python and Android Platform Tools on the new computer; on Linux also install Tesseract.
3. Run `python3 setup.py` and enter optional keys when prompted. Treat keys as secrets; copying them is optional if you do not need AI text matching.
4. Reauthorize USB debugging when prompted and verify `adb devices`.
5. Run the UI and check the first search. Navigation currently uses fixed screen coordinates developed on a 1080 × 2340 Android screen. Different screen sizes, app versions, pop-ups, and launch screens can prevent navigation or cause taps on unintended controls. Review and adapt the app-specific coordinates in `shop.py` before relying on it on another device.

## Troubleshooting

- **`adb` not found / no device:** install Platform Tools, reconnect the phone, unlock it, and accept the USB debugging prompt. Use a data-capable cable.
- **OCR unavailable:** run `.venv/bin/python -m pip install -r requirements.txt`. On Linux, also install Tesseract and check `tesseract --version`.
- **No matching price:** check the product's spelling, size, and variant; scroll or search manually if necessary. OCR and app accessibility may not expose every price. Unverifiable matches are marked unknown.
- **The wrong screen opens:** app layouts can change and current navigation uses fixed coordinates. Stop the run and check the phone before trying again.
- **The browser does not open:** copy the local URL printed by `ui.py` into a browser on the same computer.
