from flask import Flask, jsonify, render_template_string
from .database import Database
from . import config

__all__ = ['run_dashboard']

app = Flask(__name__)
db = Database()

HTML_TEMPLATE = '''
<!DOCTYPE html>
<html>
<head>
    <title>MailAgent Dashboard</title>
    <meta http-equiv="refresh" content="30">
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        body { font-family: sans-serif; margin: 40px; background-color: #f9f9f9; }
        .container { max-width: 1200px; margin: auto; background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
        table { border-collapse: collapse; width: 100%; margin-top: 10px; }
        th, td { text-align: left; padding: 12px; border-bottom: 1px solid #ddd; }
        th { background-color: #f2f2f2; }
        tr:hover { background-color: #f5f5f5; }
        .stats-container { margin-top: 30px; }
        .summary { font-size: 1.2em; margin-bottom: 20px; padding: 10px; border-left: 5px solid #4CAF50; background: #e8f5e9; }
        .charts { display: flex; flex-wrap: wrap; gap: 20px; margin-bottom: 30px; }
        .chart-box { flex: 1; min-width: 300px; padding: 15px; border: 1px solid #eee; border-radius: 8px; }
        h1, h2 { color: #333; }
    </style>
</head>
<body>
    <div class="container">
        <h1>MailAgent Autonomous AI Dashboard</h1>
        <div class="summary">
            Monitoring <strong>{{ accounts_count }}</strong> unique Gmail accounts. | Status: <span style="color: green;">Healthy</span>
        </div>

        <div class="charts">
            <div class="chart-box">
                <h2>Actions Performed</h2>
                <canvas id="actionChart"></canvas>
            </div>
            <div class="chart-box">
                <h2>Categories Distribution</h2>
                <canvas id="categoryChart"></canvas>
            </div>
        </div>

        <div class="stats-container">
            <h2>Recent Activity</h2>
            <table>
                <thead>
                    <tr>
                        <th>Timestamp</th>
                        <th>Account</th>
                        <th>Message ID</th>
                        <th>Action</th>
                        <th>Category</th>
                    </tr>
                </thead>
                <tbody>
                    {% for activity in recent_activity %}
                    <tr>
                        <td>{{ activity[4] }}</td>
                        <td>{{ activity[0] }}</td>
                        <td>{{ activity[1] }}</td>
                        <td>{{ activity[2] }}</td>
                        <td>{{ activity[3] }}</td>
                    </tr>
                    {% endfor %}
                </tbody>
            </table>

            <h2>Action Statistics (Aggregate)</h2>
            <table>
                <thead>
                    <tr>
                        <th>Account</th>
                        <th>Action</th>
                        <th>Category</th>
                        <th>Count</th>
                    </tr>
                </thead>
                <tbody>
                    {% for stat in stats %}
                    <tr>
                        <td>{{ stat[0] }}</td>
                        <td>{{ stat[1] }}</td>
                        <td>{{ stat[2] }}</td>
                        <td>{{ stat[3] }}</td>
                    </tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
    </div>

    <script>
        const stats = {{ stats | tojson }};
        const actions = {};
        const categories = {};

        stats.forEach(stat => {
            const action = stat[1];
            const category = stat[2];
            const count = stat[3];
            actions[action] = (actions[action] || 0) + count;
            categories[category] = (categories[category] || 0) + count;
        });

        const actionCtx = document.getElementById('actionChart').getContext('2d');
        new Chart(actionCtx, {
            type: 'bar',
            data: {
                labels: Object.keys(actions),
                datasets: [{
                    label: 'Actions Performed',
                    data: Object.values(actions),
                    backgroundColor: 'rgba(54, 162, 235, 0.6)',
                    borderColor: 'rgba(54, 162, 235, 1)',
                    borderWidth: 1
                }]
            },
            options: { scales: { y: { beginAtZero: true } } }
        });

        const categoryCtx = document.getElementById('categoryChart').getContext('2d');
        new Chart(categoryCtx, {
            type: 'pie',
            data: {
                labels: Object.keys(categories),
                datasets: [{
                    label: 'Categories',
                    data: Object.values(categories),
                    backgroundColor: [
                        'rgba(255, 99, 132, 0.6)',
                        'rgba(75, 192, 192, 0.6)',
                        'rgba(255, 206, 86, 0.6)',
                        'rgba(153, 102, 255, 0.6)',
                        'rgba(255, 159, 64, 0.6)'
                    ],
                    borderWidth: 1
                }]
            }
        });
    </script>
</body>
</html>
'''

@app.route('/')
def index():
    stats = db.get_stats()
    recent_activity = db.get_recent_activity(10)
    unique_accounts = set(stat[0] for stat in stats)
    return render_template_string(
        HTML_TEMPLATE,
        stats=stats,
        recent_activity=recent_activity,
        accounts_count=len(unique_accounts)
    )

@app.route('/api/stats')
def api_stats():
    return jsonify(db.get_stats())

@app.route('/health')
def health():
    return jsonify({
        "status": "healthy",
        "monitoring_accounts": len(set(stat[0] for stat in db.get_stats()))
    })

def run_dashboard(port=5000):
    app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False)
