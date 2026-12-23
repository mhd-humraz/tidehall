(() => {
  const chart = document.getElementById("attendance-chart");
  if (!chart || !window.Chart) return;
  new Chart(chart, {
    type: "doughnut",
    data: {
      labels: ["Attended", chart.dataset.label],
      datasets: [
        {
          data: [Number(chart.dataset.count), Number(chart.dataset.remaining)],
          backgroundColor: ["#116453", "#dce6e1"],
          borderWidth: 2,
        },
      ],
    },
    options: {
      responsive: true,
      animation: false,
      cutout: "72%",
      plugins: { legend: { position: "bottom" } },
    },
  });
})();
