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
        body { font-family: sans-serif; margin: 40px; background-color: #f4f7f6; color: #333; }
        .container { max-width: 1200px; margin: auto; background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
        h1, h2 { color: #2c3e50; }
        table { border-collapse: collapse; width: 100%; margin-top: 10px; }
        th, td { text-align: left; padding: 12px; border-bottom: 1px solid #ddd; }
        th { background-color: #ecf0f1; }
        tr:hover { background-color: #f9f9f9; }
        .summary { font-size: 1.1em; margin-bottom: 20px; padding: 10px; background: #e8f4fd; border-radius: 4px; }
        .charts-flex { display: flex; flex-wrap: wrap; gap: 20px; margin-bottom: 30px; }
        .chart-box { flex: 1; min-width: 300px; padding: 15px; border: 1px solid #eee; border-radius: 8px; }
    </style>
</head>
<body>
    <div class="container">
        <h1>🤖 MailAgent Autonomous Dashboard</h1>
        <div class="summary">
            Monitoring <strong>{{ accounts_count }}</strong> Gmail accounts. | Status: <span style="color: green; font-weight: bold;">Healthy</span>
        </div>

        <div class="charts-flex">
            <div class="chart-box">
                <h3>Actions Performed</h3>
                <canvas id="actionChart"></canvas>
            </div>
            <div class="chart-box">
                <h3>Category Distribution</h3>
                <canvas id="categoryChart"></canvas>
            </div>
        </div>

        <h2>Action Statistics</h2>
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

        <h2>Recent Activity</h2>
        <table>
            <thead>
                <tr>
                    <th>Time</th>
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

        new Chart(document.getElementById('actionChart'), {
            type: 'bar',
            data: {
                labels: Object.keys(actions),
                datasets: [{
                    label: 'Count',
                    data: Object.values(actions),
                    backgroundColor: '#3498db'
                }]
            },
            options: { responsive: true, scales: { y: { beginAtZero: true } } }
        });

        new Chart(document.getElementById('categoryChart'), {
            type: 'pie',
            data: {
                labels: Object.keys(categories),
                datasets: [{
                    data: Object.values(categories),
                    backgroundColor: ['#e74c3c', '#2ecc71', '#f1c40f', '#9b59b6', '#34495e']
                }]
            },
            options: { responsive: true }
        });
    </script>
</body>
</html>
'''

@app.route('/')
def index():
    stats = db.get_stats()
    recent_activity = db.get_recent_activity(15)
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
