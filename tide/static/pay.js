const pay = document.querySelector("#pay");
pay.onclick = () => {
  const message = document.querySelector("#feedback");
  if (!window.Razorpay) {
    message.textContent = "Checkout failed to load. Reload and try again.";
    return;
  }
  const checkout = new Razorpay({
    key: pay.dataset.key,
    order_id: pay.dataset.order,
    amount: Number(pay.dataset.amount),
    currency: "INR",
    name: "Tidehall",
    description: "Test event admission",
    handler(result) {
      const form = document.querySelector("#verify");
      for (const field of [
        "razorpay_order_id",
        "razorpay_payment_id",
        "razorpay_signature",
      ])
        form.elements[field].value = result[field];
      message.textContent = "Verifying payment…";
      form.submit();
    },
    modal: {
      ondismiss() {
        pay.disabled = false;
      },
    },
  });
  checkout.on("payment.failed", () => {
    message.textContent =
      "Payment failed. Retry while your reservation is active.";
  });
  pay.disabled = true;
  checkout.open();
};
