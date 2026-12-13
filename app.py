from dotenv import load_dotenv

from smartmess import create_app

load_dotenv()
app = create_app()

if __name__ == "__main__":
    app.run(debug=False, port=5000)
