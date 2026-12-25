"use strict";

const { sandbox, token, price, account, success } = document.getElementById("checkout").dataset;
if (window.Paddle) {
  if (sandbox === "true") Paddle.Environment.set("sandbox");
  Paddle.Initialize({ token });
  const open = () => Paddle.Checkout.open({
    items: [{ priceId: price, quantity: 1 }],
    customData: { account_id: account },
    settings: { successUrl: success },
  });
  document.getElementById("open").addEventListener("click", open);
  open();
} else {
  document.getElementById("status").textContent =
    "Checkout could not load. Check any content blockers and reload.";
}
