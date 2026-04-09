// Core calculator architecture
// Cache DOM elements for later use
const displayEl = document.getElementById('display');
const buttonEls = document.querySelectorAll('.calc-btn');

/**
 * Calculator class encapsulates the logic for building and evaluating
 * arithmetic expressions. It does not directly manipulate the DOM; UI
 * event handlers can use an instance of this class and the cached elements
 * above to update the display.
 */
class Calculator {
  constructor() {
    /**
     * The current expression as a string, e.g. "12+7*3".
     * @type {string}
     */
    this.expression = '';
  }

  /**
   * Append a digit or operator to the current expression.
   * @param {string} value - The character to add (e.g., "1", "+", "*").
   * @returns {string} The updated expression.
   */
  input(value) {
    this.expression += value;
    return this.expression;
  }

  /**
   * Reset the calculator to its initial state.
   */
  clear() {
    this.expression = '';
  }

  /**
   * Remove the last character from the expression.
   */
  backspace() {
    this.expression = this.expression.slice(0, -1);
  }

  /**
   * Safely evaluate the current expression.
   * @returns {number} The result of the evaluation.
   * @throws {Error} If the expression is invalid or results in division by zero.
   */
  evaluate() {
    // Trim any trailing operators that would cause a syntax error.
    const expr = this.expression.trim();
    try {
      // Using Function constructor provides a simple way to evaluate
      // arithmetic without exposing the full eval environment.
      const result = Function('return ' + expr)();
      // Detect division by zero – JavaScript yields Infinity or -Infinity.
      if (result === Infinity || result === -Infinity) {
        throw new Error('Invalid expression');
      }
      // Also guard against NaN results.
      if (Number.isNaN(result)) {
        throw new Error('Invalid expression');
      }
      // Store the result as the new expression so subsequent inputs work.
      this.expression = String(result);
      return result;
    } catch (e) {
      // Any syntax errors or the explicit division‑by‑zero error are
      // re‑thrown as a generic "Invalid expression" error.
      throw new Error('Invalid expression');
    }
  }

  /**
   * Retrieve the current display value.
   * @returns {string} The expression or the most recent result.
   */
  getDisplay() {
    return this.expression;
  }
}

// Export the class to the global scope for other scripts (e.g., UI handlers).
window.Calculator = Calculator;

// Export the cached DOM elements as well for convenience.
window.displayEl = displayEl;
window.buttonEls = buttonEls;

// ------------------------------------------------------------
// UI wiring: connect Calculator logic to the DOM
// ------------------------------------------------------------

// Instantiate a calculator instance for this page.
const calc = new Calculator();

/**
 * Update the calculator display element with the provided value.
 * @param {string} value - The string to show on the display.
 */
function updateDisplay(value) {
  displayEl.textContent = value;
}

/**
 * Handle a button press value and route it to the appropriate Calculator method.
 * @param {string} val - The data-value attribute of the pressed button.
 */
function handleInput(val) {
  // Digits and basic operators are handled directly via input().
  if (/^[0-9+\-*/.]$/.test(val)) {
    calc.input(val);
    updateDisplay(calc.getDisplay());
    return;
  }

  switch (val) {
    case '=':
      try {
        const result = calc.evaluate();
        updateDisplay(String(result));
      } catch (e) {
        updateDisplay('Error');
      }
      break;
    case 'C':
      calc.clear();
      updateDisplay('');
      break;
    case '←':
      calc.backspace();
      updateDisplay(calc.getDisplay());
      break;
    default:
      // Unsupported values are ignored.
      break;
  }
}

// Attach click listeners to each calculator button.
buttonEls.forEach(btn => {
  btn.addEventListener('click', () => {
    const val = btn.dataset.value;
    handleInput(val);
  });
});
